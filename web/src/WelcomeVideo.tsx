// A large video over the start page on a browser's first visit. "Seen" is kept
// in the browser, never by IP address: the site promises not to store those, and
// one address can be many people. YouTube is contacted only after a click.
import { useEffect, useRef, useState } from "react";
import { useLang } from "./i18n";
import { WELCOME_VIDEO } from "./welcome";

const SEEN = "welcome-video";

function firstVisit(): boolean {
  try {
    return window.localStorage.getItem(SEEN) !== WELCOME_VIDEO;
  } catch {
    return false; // it could not be remembered, so it would return on every visit
  }
}

const TITLE = { lt: "Susipažinkite su Seimoteka", en: "Meet Seimoteka" };

/** The video behind a play button, also shown on the page on how it works. */
export function WelcomePlayer() {
  const { lang } = useLang();
  const [playing, setPlaying] = useState(false);
  const lt = lang === "lt";
  if (playing) {
    return (
      // The site sends no referrer, and YouTube refuses to play without one.
      <iframe
        className="block aspect-video w-full"
        title={TITLE[lang]}
        src={`https://www.youtube-nocookie.com/embed/${WELCOME_VIDEO}?autoplay=1&rel=0&playsinline=1`}
        referrerPolicy="strict-origin-when-cross-origin"
        allow="autoplay; encrypted-media; fullscreen"
      />
    );
  }
  return (
    <button
      type="button"
      onClick={() => setPlaying(true)}
      className="flex aspect-video w-full cursor-pointer flex-col items-center justify-center gap-2 bg-[#006d55] text-white hover:bg-[#00765c]"
    >
      <svg width="48" height="48" viewBox="0 0 48 48" aria-hidden="true">
        <circle cx="24" cy="24" r="24" fill="white" />
        <path d="M19 14v20l16-10z" fill="#123c34" />
      </svg>
      <span className="font-medium">{lt ? "Žiūrėti vaizdo įrašą" : "Watch the video"}</span>
      <span className="text-xs">{lt ? "Bus įkeltas „YouTube“ grotuvas" : "Loads the YouTube player"}</span>
    </button>
  );
}

export default function WelcomeVideo({ home }: { home: boolean }) {
  const { lang } = useLang();
  const [open, setOpen] = useState(() => home && WELCOME_VIDEO !== "" && firstVisit());
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (!open) return;
    if (!dialog.current?.open) dialog.current?.showModal();
    try {
      window.localStorage.setItem(SEEN, WELCOME_VIDEO);
    } catch {
      // nothing to remember it with
    }
  }, [open]);
  if (!open) return null;

  return (
    // Half the window wide, more on a small one, and never taller than it.
    <dialog
      ref={dialog}
      aria-label={TITLE[lang]}
      onClose={() => setOpen(false)}
      onClick={(event) => event.target === event.currentTarget && setOpen(false)}
      className="m-auto w-[min(max(50vw,44rem),calc(100vw-2rem),130vh)] max-w-none overflow-hidden rounded-2xl bg-[#123c34] text-white shadow-2xl backdrop:bg-black/60"
    >
      <div className="flex items-center justify-between pl-5 text-lg font-medium">
        {TITLE[lang]}
        <button
          type="button"
          onClick={() => setOpen(false)}
          aria-label={lang === "lt" ? "Uždaryti vaizdo įrašą" : "Close the video"}
          className="size-14 cursor-pointer text-2xl hover:bg-white/10"
        >
          ×
        </button>
      </div>
      <WelcomePlayer />
    </dialog>
  );
}
