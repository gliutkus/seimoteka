"""Voice profiles: each person's combined voice, kept on this computer only.

A voice sample is one confirmed stretch of a known person's speech: an MP's
labelled turns in one Seimas sitting (ingest.interviews.sittings), or a voice a
person confirmed in a reviewed interview. A voice profile is the mean of one
person's samples for one speaker model. Both are biometric data under GDPR Art. 9
(docs/adr/0001-automatic-voice-naming.md), so they live in STORE: outside the
repository, never in the database, never in the deployed image. The working files
of a sitting (word times, aligned turns) are not voices and stay in data/.

STORE/samples/<kind>/<source>/ holds items.json (who, how many seconds) and
vectors.npz (one row per item, one array per speaker model); kind is sittings or
interviews. From files/:

    uv run --group asr python -m ingest.interviews.profiles coverage
    uv run --group asr python -m ingest.interviews.profiles backup DIRECTORY
    uv run --group asr python -m ingest.interviews.profiles restore FILE

A backup is one file, encrypted with AES-256-GCM under a key derived (scrypt)
from a passphrase: VOICE_BACKUP_PASSPHRASE in .env, or asked for.
"""

from __future__ import annotations

import argparse
import getpass
import importlib
import io
import json
import os
import secrets
import shutil
import sys
import tarfile
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

from . import audio

SAMPLE_RATE = audio.SAMPLE_RATE
PIECE = 10.0  # seconds of audio per embedding
MIN_PIECE = 3.0
THREADS = 4  # per speaker model: the machine stays usable during a harvest


def default_store() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Seimoteka" / "voices"
    return Path.home() / ".local" / "share" / "seimoteka" / "voices"


STORE = Path(os.environ.get("VOICE_STORE") or default_store()).expanduser()

RELEASE = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
    "speaker-recongition-models/"
)
# Speaker models released for sherpa-onnx, with the release's checksums. All six
# were compared in VOICES.md; CHOSEN are the ones profiles are built with.
SPEAKER_MODELS = {
    "resnet34": (
        "wespeaker_en_voxceleb_resnet34.onnx",
        "5ef208a9da1453335308a6b6f4e6dfbd7e183a38b604de0a57664f45d257fe94",
    ),
    "resnet293": (
        "wespeaker_en_voxceleb_resnet293_LM.onnx",
        "f65dbc820e534eef64ae12d1e289e20244d60e60f7f00d7b092092b1c458be2e",
    ),
    "campplus": (
        "wespeaker_en_voxceleb_CAM++_LM.onnx",
        "231fe146b6ee64ffc39042e9953a1640fa3bd28c043ff3fcf0ea619e3aacb7ae",
    ),
    "titanet": (
        "nemo_en_titanet_large.onnx",
        "d51abcf31717ef28162f26acb9d44dd4127c3d44c9b8624f699f3425daca8e77",
    ),
    "eres2netv2": (
        "3dspeaker_speech_eres2netv2_sv_zh-cn_16k-common.onnx",
        "eda0bf86422a9725a3523d5a1d3d75dedf340664e0ba65cfc1c7b2a78b6cf0b5",
    ),
    "campplus_zh_en": (
        "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx",
        "53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b",
    ),
}
CHOSEN = ("campplus_zh_en", "titanet")


# --- Embedding --------------------------------------------------------------


def extractor(name: str):
    """One speaker model, downloaded once and checked against its SHA-256."""
    import sherpa_onnx

    voices = importlib.import_module("ingest.interviews.voices")
    filename, sha = SPEAKER_MODELS[name]
    path = voices.MODELS / filename
    if not (path.exists() and audio.sha256(path) == sha):
        voices.fetch_model({"url": RELEASE + filename, "path": filename, "sha256": sha})
    config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
        model=str(path), num_threads=THREADS
    )
    return sherpa_onnx.SpeakerEmbeddingExtractor(config)


class Wav:
    """A 16 kHz mono WAV file read piece by piece: a sitting runs for hours."""

    def __init__(self, path: Path):
        import wave

        self.file = wave.open(str(path))

    def close(self) -> None:
        self.file.close()

    def __enter__(self) -> Wav:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def seconds(self) -> float:
        return self.file.getnframes() / SAMPLE_RATE

    def __getitem__(self, span: tuple[float, float]):
        import numpy as np

        start, end = span
        self.file.setpos(min(int(start * SAMPLE_RATE), self.file.getnframes()))
        frames = self.file.readframes(max(0, int((end - start) * SAMPLE_RATE)))
        return np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0


def pieces(spans: list[tuple[float, float]], limit: float) -> list[tuple]:
    """PIECE-second pieces of the spans, at most `limit` seconds of them, spread
    evenly over all the spans."""
    import numpy as np

    every = []
    for start, end in spans:
        t = start
        while end - t >= MIN_PIECE:
            every.append((t, min(t + PIECE, end)))
            t += PIECE
    keep = int(limit // PIECE)
    if len(every) > keep:
        every = [every[i] for i in np.linspace(0, len(every) - 1, keep).astype(int)]
    return every


def embed_groups(wav: Wav, groups: list[list[tuple]], models=CHOSEN) -> dict:
    """Model name -> one unit vector per group of pieces (the mean of the pieces'
    unit vectors). One model is loaded at a time, so memory stays bounded."""
    import numpy as np

    out = {}
    for name in models:
        ex = extractor(name)
        rows = []
        for parts in groups:
            vectors = []
            for span in parts:
                stream = ex.create_stream()
                stream.accept_waveform(SAMPLE_RATE, wav[span])
                stream.input_finished()
                v = np.array(ex.compute(stream))
                norm = float(np.linalg.norm(v))
                if norm > 0:
                    vectors.append(v / norm)
            if not vectors:
                raise ValueError("no non-zero voice embeddings extracted")
            mean = np.mean(vectors, axis=0)
            mean_norm = float(np.linalg.norm(mean))
            rows.append(mean / mean_norm if mean_norm > 0 else mean)
        out[name] = np.array(rows)
        del ex
    return out


# --- The store --------------------------------------------------------------


VALID_KINDS = frozenset({"sittings", "interviews", "unreviewed", "hosts"})


def source_dir(kind: str, source: str) -> Path:
    if kind not in VALID_KINDS:
        raise ValueError(f"invalid sample kind: {kind!r}")
    if (
        not source
        or "/" in source
        or "\\" in source
        or source in (".", "..")
        or ".." in source
    ):
        raise ValueError(f"invalid sample source: {source!r}")
    return STORE / "samples" / kind / source


def has_samples(kind: str, source: str) -> bool:
    return (source_dir(kind, source) / "vectors.npz").exists()


def save_samples(kind: str, source: str, items: list[dict], vectors: dict) -> None:
    """Write one source's samples whole or not at all."""
    import numpy as np

    os.makedirs(STORE, mode=0o700, exist_ok=True)
    os.chmod(STORE, 0o700)
    folder = source_dir(kind, source)
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / "vectors.part.npz"
    np.savez(part, **vectors)
    (folder / "items.part.json").write_text(json.dumps(items, ensure_ascii=False))
    (folder / "items.part.json").replace(folder / "items.json")
    part.replace(folder / "vectors.npz")


def read_source(kind: str, source: str) -> tuple[list[dict], dict] | None:
    import numpy as np

    folder = source_dir(kind, source)
    if not (folder / "vectors.npz").exists():
        return None
    with np.load(folder / "vectors.npz", allow_pickle=False) as data:
        vectors = {name: data[name] for name in data.files}
    return json.loads((folder / "items.json").read_text()), vectors


def confirm(source: str, people: dict[str, dict | None]) -> int:
    """A reviewed video's voices become voice samples of the people a person
    assigned them to (voice -> {"mp_id", "name"}, or None for nobody). Voices
    nobody was assigned to stay out. Returns how many samples were kept."""
    found = read_source("unreviewed", source)
    if found is None:
        return 0
    items, vectors = found
    keep = [i for i, item in enumerate(items) if people.get(item["voice"])]
    named = [{**items[i], "mp_id": people[items[i]["voice"]].get("mp_id"),
              "name": people[items[i]["voice"]]["name"]} for i in keep]  # fmt: skip
    if named:
        save_samples("interviews", source, named,
                     {m: v[keep] for m, v in vectors.items()})  # fmt: skip
    shutil.rmtree(source_dir("unreviewed", source))
    return len(named)


def unconfirm(source: str) -> None:
    """A video taken out of the knowledge base is reviewed again: its samples go
    back to unreviewed, without names."""
    found = read_source("interviews", source)
    if found is None:
        return
    items, vectors = found
    bare = [{"voice": it["voice"], "seconds": it["seconds"]} for it in items]
    save_samples("unreviewed", source, bare, vectors)
    shutil.rmtree(source_dir("interviews", source))


def samples(kind: str, model: str) -> list[dict]:
    """Every sample of a kind that has a vector from `model`, with its source."""
    import numpy as np

    out = []
    for f in sorted((STORE / "samples" / kind).glob("*/vectors.npz")):
        with np.load(f, allow_pickle=False) as vectors:
            if model not in vectors:
                continue
            rows = vectors[model]
        items = json.loads((f.parent / "items.json").read_text())
        for item, v in zip(items, rows, strict=True):
            out.append({**item, "source": f.parent.name, "vector": v})
    return out


def unit(v):
    import numpy as np

    norms = np.linalg.norm(v, axis=-1, keepdims=True)
    return np.divide(v, norms, out=np.zeros_like(v, dtype=float), where=norms > 0)


def profiles(items: list[dict]) -> tuple:
    """(mean, {person id: profile}) from sitting samples: each sample has the mean
    of all samples taken away, and a person's profile is the unit mean of their
    centred samples weighted by seconds."""
    import numpy as np

    mean = np.mean([it["vector"] for it in items], axis=0)
    acc: dict[int, object] = defaultdict(lambda: 0)
    for it in items:
        acc[it["mp_id"]] = acc[it["mp_id"]] + unit(it["vector"] - mean) * it["seconds"]
    return mean, {m: unit(v) for m, v in acc.items()}


def coverage(model: str = CHOSEN[0]) -> dict[int, dict]:
    """Person id -> seconds of sitting speech and the sittings it comes from."""
    out: dict[int, dict] = {}
    for it in samples("sittings", model):
        row = out.setdefault(
            it["mp_id"], {"name": it["name"], "seconds": 0, "sittings": 0}
        )
        row["seconds"] += it["seconds"]
        row["sittings"] += 1
    return out


def print_coverage(roster: dict[str, int]) -> None:
    """Every MP in the roster, the same way: seconds of speech in their profile."""
    have = coverage()
    rows = sorted(
        ((name, have.get(mp_id, {})) for name, mp_id in roster.items()),
        key=lambda r: (r[1].get("seconds", 0), r[0]),
    )
    for name, row in rows:
        seconds, count = row.get("seconds", 0), row.get("sittings", 0)
        print(f"{seconds:>6} s  {count:>2} sittings  {name}")
    with_profile = sum(1 for _, row in rows if row)
    print(f"\n{with_profile} of {len(rows)} MPs have a voice profile; store: {STORE}")


# --- Matching ---------------------------------------------------------------

THRESHOLD = 0.60  # starting point from VOICES.md; shadow mode moves it
MIN_VOICE = 20.0  # seconds a voice needs before it is matched
VOICE_SECONDS = 180.0  # at most this much of a voice is embedded


class Matcher:
    """Scores interview voices against every MP's voice profile, the same way for
    everyone: centred cosine per model, averaged over the models.

    Sitting samples are centred by their own mean, interview voices by the mean
    of the confirmed interview voices from other videos, so the change of
    microphone is taken out on both sides."""

    def __init__(self, models=CHOSEN, exclude: str | None = None):
        import numpy as np

        self.models = models
        self.tables, self.means = {}, {}
        for model in models:
            items = samples("sittings", model)
            if not items:
                raise LookupError(f"no voice profiles for {model} in {STORE}")
            _, table = profiles(items)
            self.tables[model] = table
            others = [it["vector"] for it in samples("interviews", model)
                      if it["source"] != exclude]  # fmt: skip
            self.means[model] = np.mean(others, axis=0) if others else 0
        self.ids = sorted(set.intersection(*(set(t) for t in self.tables.values())))
        # Confirmed hosts, centred like interview voices: they are interview voices.
        self.hosts = {}
        for model in models:
            acc = defaultdict(list)
            for it in samples("hosts", model):
                acc[it["name"]].append(unit(it["vector"] - self.means[model]))
            self.hosts[model] = {n: unit(np.mean(v, axis=0)) for n, v in acc.items()}
        self.host_names = sorted(
            set.intersection(*(set(h) for h in self.hosts.values()))
        )

    def scores(self, vectors: dict) -> list[list[tuple[float, int]]]:
        """For each voice (one row per model in `vectors`), every MP's score,
        best first."""
        import numpy as np

        total = 0
        for model in self.models:
            refs = np.array([self.tables[model][m] for m in self.ids])
            total = total + unit(vectors[model] - self.means[model]) @ refs.T
        total = total / len(self.models)
        return [
            sorted(zip(row.tolist(), self.ids, strict=True), reverse=True)
            for row in np.atleast_2d(total)
        ]

    def host(self, vectors: dict) -> list[tuple[float, str] | None]:
        """For each voice, the most similar confirmed host and the score."""
        import numpy as np

        if not self.host_names:
            return [None] * len(next(iter(vectors.values())))
        total = 0
        for model in self.models:
            refs = np.array([self.hosts[model][n] for n in self.host_names])
            total = total + unit(vectors[model] - self.means[model]) @ refs.T
        total = np.atleast_2d(total / len(self.models))
        return [(float(row.max()), self.host_names[int(row.argmax())])
                for row in total]  # fmt: skip


# --- Encrypted backup -------------------------------------------------------

MAGIC_V1 = b"SEIMVOX1"
MAGIC = b"SEIMVOX2"


def key_for(passphrase: str, salt: bytes, *, n: int = 2**17) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

    if not passphrase:
        raise ValueError("backup passphrase must not be empty")
    return Scrypt(salt=salt, length=32, n=n, r=8, p=1).derive(passphrase.encode())


def passphrase() -> str:
    from dotenv import load_dotenv

    load_dotenv()
    found = os.environ.get("VOICE_BACKUP_PASSPHRASE")
    secret = found or getpass.getpass("Backup passphrase: ")
    if not secret:
        raise SystemExit("backup passphrase must not be empty")
    return secret


def backup(directory: Path, secret: str) -> Path:
    """The whole store as one encrypted file in `directory`."""
    if not secret:
        raise ValueError("backup passphrase must not be empty")
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if not (STORE / "samples").exists():
        raise SystemExit(f"nothing to back up: {STORE} holds no samples")
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        tar.add(STORE / "samples", arcname="samples")
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    sealed = AESGCM(key_for(secret, salt)).encrypt(nonce, buffer.getvalue(), MAGIC)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"seimoteka-voices-{stamp}.enc"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(MAGIC + salt + nonce + sealed)
    return path


def restore(path: Path, secret: str, force: bool = False) -> None:
    """Unpack a backup into the store; refuses to overwrite samples unless forced."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if (STORE / "samples").exists() and not force:
        raise SystemExit(f"{STORE} already holds samples; restore with --force")
    data = path.read_bytes()
    if data.startswith(MAGIC):
        magic, n = MAGIC, 2**17
    elif data.startswith(MAGIC_V1):
        magic, n = MAGIC_V1, 2**15
    else:
        raise SystemExit(f"{path} is not a voice backup")
    salt, nonce, sealed = data[8:24], data[24:36], data[36:]
    plain = AESGCM(key_for(secret, salt, n=n)).decrypt(nonce, sealed, magic)
    os.makedirs(STORE, mode=0o700, exist_ok=True)
    os.chmod(STORE, 0o700)
    with tarfile.open(fileobj=io.BytesIO(plain), mode="r:gz") as tar:
        tar.extractall(STORE, filter="data")


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("coverage")
    b = sub.add_parser("backup")
    b.add_argument("directory", type=Path)
    r = sub.add_parser("restore")
    r.add_argument("file", type=Path)
    r.add_argument("--force", action="store_true")
    args = p.parse_args(argv)
    if args.command == "coverage":
        import psycopg

        from .. import config
        from . import jobs

        with psycopg.connect(config.DATABASE_URL) as conn:
            print_coverage(jobs.roster(conn))
    elif args.command == "backup":
        print(backup(args.directory, passphrase()))
    else:
        restore(args.file, passphrase(), args.force)


if __name__ == "__main__":
    main()
