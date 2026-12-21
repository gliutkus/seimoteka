/** A video in YouTube's own player, opened at a moment in it. */
export default function YouTube({ id, title, start = 0, end, autoplay = false }: {
  id: string;
  title: string;
  start?: number;
  end?: number;
  autoplay?: boolean;
}) {
  const query = new URLSearchParams({
    start: String(Math.floor(start)),
    ...(end !== undefined && { end: String(Math.ceil(end)) }),
    autoplay: autoplay ? "1" : "0",
    rel: "0",
  });
  return (
    // The site sends no referrer, and YouTube refuses to play without one.
    <iframe
      className="youtube"
      title={title}
      src={`https://www.youtube-nocookie.com/embed/${encodeURIComponent(id)}?${query}`}
      referrerPolicy="strict-origin-when-cross-origin"
      allow="autoplay; encrypted-media; fullscreen"
    />
  );
}
