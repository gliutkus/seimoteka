"""The command line: `uv run python -m ingest.interviews --help`."""

from __future__ import annotations

import argparse
import re
import sys

import psycopg

from ingest import interviews

from .. import config, youtube
from . import auto, bulk, jobs, shadow, sittings, store, worker


def plain_ids(argv: list[str]) -> list[str]:
    """The arguments, with a video id that starts with "-" not read as an option."""
    if len(argv) < 2 or not re.fullmatch(r"-\w[\w-]{9}", argv[1]):
        return argv
    options = [a for a in argv[2:] if a.startswith("--")]
    rest = [a for a in argv[2:] if not a.startswith("--")]
    return [argv[0], *options, "--", argv[1], *rest]


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        description=interviews.__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = ap.add_subparsers(dest="command", required=True)
    begin = sub.add_parser("start", help="create a job and run it in the background")
    begin.add_argument("link")
    begin.add_argument(
        "--mp", action="append", default=[], help="an MP who speaks, as on the roster"
    )
    begin.add_argument(
        "--other", action="append", default=[], help="anyone else who speaks"
    )
    begin.add_argument("--voices", type=int, help="how many voices, if known")
    sub.add_parser("run", help="process a job now").add_argument("video_id")
    pairs = sub.add_parser("assign", help="say who each voice is: A=1 B=2 C=-")
    pairs.add_argument("video_id")
    pairs.add_argument("pairs", nargs="+")
    loading = sub.add_parser("load", help="load a reviewed job")
    loading.add_argument("video_id")
    loading.add_argument(
        "--allow-unlimited",
        action="store_true",
        help="accept a key without a credit limit",
    )
    sub.add_parser(
        "remove", help="take a video out of the knowledge base"
    ).add_argument("video_id")
    sub.add_parser(
        "match", help="score a job's voices against the voice profiles (shadow mode)"
    ).add_argument("video_id")
    sub.add_parser(
        "auto", help="name and load the jobs under review that the voice rule allows"
    )
    sub.add_parser("tally", help="write reports/voices.md from the shadow tests")
    batch = sub.add_parser(
        "prepare",
        help="prepare the next harvested videos for review, one after another",
    )
    batch.add_argument("count", type=int, help="how many videos")
    batch.add_argument("--begun", action="store_true", help=argparse.SUPPRESS)
    sub.add_parser("list", help="show the jobs")
    args = ap.parse_args(plain_ids(sys.argv[1:] if argv is None else argv))

    if args.command == "start":
        with psycopg.connect(config.DATABASE_URL) as conn:
            people = jobs.participants(jobs.roster(conn), args.mp, args.other)
        job = jobs.start(args.link, people, voices=args.voices)
        print(f"started {job['video_id']}; follow it with the list command")
    elif args.command == "run":
        job = worker.run(args.video_id)
        print(f"{args.video_id}: {job['state']} {job.get('error') or ''}")
    elif args.command == "assign":
        job = jobs.read_job(args.video_id)
        if job is None:
            raise SystemExit(f"no job for {args.video_id}")
        labels = {v["label"]: str(v["voice"]) for v in job.get("voices") or []}
        wanted = {}
        for pair in args.pairs:
            label, _, who = pair.partition("=")
            if label not in labels:
                raise SystemExit(f"no voice {label}; voices: {', '.join(labels)}")
            wanted[labels[label]] = None if who in ("-", "") else int(who) - 1
        worker.assign(job, wanted)
    elif args.command == "load":
        job = store.load(args.video_id, allow_unlimited=args.allow_unlimited)
        print(f"{args.video_id}: {job['state']} {job.get('error') or ''}")
    elif args.command == "remove":
        store.remove(args.video_id)
    elif args.command == "prepare":
        with psycopg.connect(config.DATABASE_URL) as conn:
            members = jobs.roster(conn)
        for job in bulk.run(members, args.count, begun=args.begun):
            print(f"{job['video_id']}: {job['state']} {job.get('error') or ''}")
    elif args.command == "auto":
        for job in jobs.all_jobs():
            if job["state"] != "review":
                continue
            job = auto.name_and_load(job["video_id"])
            if job["state"] == "loaded":
                links = ", ".join(p["url"] for p in auto.to_check(job))
                print(f"{job['video_id']}: loaded; {links}")
            else:
                print(f"{job['video_id']}: waits for a person {job.get('error') or ''}")
    elif args.command == "tally":
        print(shadow.report(jobs.all_jobs(), config.ROOT / "reports" / "voices.md"))
    elif args.command == "match":
        job = jobs.read_job(args.video_id)
        if job is None or job["state"] != "review":
            raise SystemExit("only a job under review is matched")
        folder = jobs.job_dir(args.video_id)
        utterances = youtube.read(folder / "utterances.json")
        wav = sittings.fetch_wav(args.video_id, folder)  # kept for the review page
        job = shadow.match(job, utterances, wav)
        for voice, row in job["shadow"]["voices"].items():
            print(f"voice {voice}: pick {row['pick']}  top {row['top']}")
    else:
        for job in jobs.all_jobs():
            stage, title = job.get("stage") or "", job.get("title") or job["url"]
            print(f"{job['video_id']}  {job['state']:<12} {stage}  {title}")
            for n, person in enumerate(job["participants"], 1):
                print(f"    {n}. {person['name']}{' (MP)' if person['mp_id'] else ''}")
            for voice in job.get("voices") or []:
                share = f"{voice['share']:.0%}"
                print(f"    voice {voice['label']}: {voice['seconds']} s, {share}")
            if job.get("error"):
                print(f"    error: {job['error']}")


if __name__ == "__main__":
    main()
