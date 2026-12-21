// Signing in: who is signed in, the header's button, and the dialog with a code
// by email or another service's sign-in. Which of them are offered, and how many
// questions are left without an account, comes from the API (api/accounts.py).
import { confirmed } from "./confirm";
import {
  createContext,
  type FormEvent,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";
import { type Account, ApiError, deleteAccount, getAccount, logOut, sendCode, verifyCode } from "./api/client";
import { useLang } from "./i18n";
import { happened } from "./track";
import "./account.css";

const PROVIDERS = { google: "Google", microsoft: "Microsoft", facebook: "Facebook" };

const lt = {
  signIn: "Prisijungti",
  account: "Paskyra",
  signedInAs: "Prisijungta:",
  noEmail: "Prisijungta",
  stats: "Statistika",
  review: "Interviu peržiūra",
  signOut: "Atsijungti",
  remove: "Ištrinti paskyrą",
  cancel: "Atšaukti",
  removeSure: "Ištrinti paskyrą? Jos atkurti nebus galima.",
  title: "Prisijunkite arba užsiregistruokite",
  intro: "Slaptažodžio nereikia. Jei paskyros dar neturite, ji bus sukurta.",
  usedUp: (n: number) =>
    `Be paskyros galima užduoti tiek klausimų: ${n}. Norėdami klausti toliau, prisijunkite. Balsavimus, partijas ir Seimo narius galite naršyti ir neprisijungę.`,
  with: (name: string) => `Tęsti su ${name}`,
  or: "arba",
  email: "El. paštas",
  send: "Gauti kodą",
  sent: (email: string) => `Kodą išsiuntėme adresu ${email}. Jis galioja 10 minučių.`,
  code: "6 skaitmenų kodas",
  confirm: "Patvirtinti",
  otherEmail: "Kitas adresas arba naujas kodas",
  privacy: "Paskyroje saugomas tik el. paštas arba pasirinktos paslaugos suteiktas ID. Klausimai su paskyra nesiejami.",
  close: "Užverti",
  left: (n: number) => `Liko klausimų be registracijos: ${n}`,
  errors: {
    bad_email: "Patikrinkite el. pašto adresą.",
    too_many_codes: "Per daug kodų per valandą. Pabandykite vėliau.",
    email_failed: "Nepavyko išsiųsti laiško. Pabandykite vėliau.",
    wrong_code: "Kodas neteisingas.",
    code_expired: "Kodas nebegalioja. Paprašykite naujo.",
    provider: "Prisijungti nepavyko. Pabandykite dar kartą.",
    other: "Nepavyko. Pabandykite dar kartą.",
  } as Record<string, string>,
};
const en: typeof lt = {
  signIn: "Sign in",
  account: "Account",
  signedInAs: "Signed in as",
  noEmail: "Signed in",
  stats: "Statistics",
  review: "Interview review",
  signOut: "Sign out",
  remove: "Delete account",
  cancel: "Cancel",
  removeSure: "Delete your account? This cannot be undone.",
  title: "Sign in or register",
  intro: "No password needed. If you have no account yet, one is created.",
  usedUp: (n) =>
    `You can ask ${n} questions without an account. Sign in to ask more. Votes, parties and MPs stay open to everyone.`,
  with: (name) => `Continue with ${name}`,
  or: "or",
  email: "Email",
  send: "Get a code",
  sent: (email) => `We sent a code to ${email}. It works for 10 minutes.`,
  code: "6-digit code",
  confirm: "Confirm",
  otherEmail: "Another address or a new code",
  privacy: "An account holds only your email or the ID from the service you choose. Questions are not linked to it.",
  close: "Close",
  left: (n) => `Questions left without registering: ${n}`,
  errors: {
    bad_email: "Check the email address.",
    too_many_codes: "Too many codes this hour. Please try again later.",
    email_failed: "Could not send the email. Please try again later.",
    wrong_code: "The code is wrong.",
    code_expired: "The code no longer works. Ask for a new one.",
    provider: "Could not sign in. Please try again.",
    other: "That did not work. Please try again.",
  },
};
const useWords = () => (useLang().lang === "lt" ? lt : en);

interface AccountState {
  account: Account | null; // null until known, or when the API does not answer
  refresh: () => Promise<void>;
  signIn: () => void; // opens the dialog
}

const AccountContext = createContext<AccountState>({ account: null, refresh: async () => {}, signIn: () => {} });
export const useAccount = () => useContext(AccountContext);

export function AccountProvider({ children }: { children: ReactNode }) {
  const [account, setAccount] = useState<Account | null>(null);
  // A provider sends people back with ?signin=failed when it did not work.
  const [failed, setFailed] = useState(() => new URLSearchParams(window.location.search).get("signin") === "failed");
  const [open, setOpen] = useState(failed);
  const refresh = useCallback(() => getAccount().then(setAccount, () => {}), []);
  useEffect(() => {
    void refresh();
    const url = new URL(window.location.href);
    if (url.searchParams.has("signin")) {
      url.searchParams.delete("signin");
      window.history.replaceState(null, "", url);
    }
  }, [refresh]);
  const close = () => {
    setOpen(false);
    setFailed(false);
  };
  return (
    <AccountContext.Provider value={{ account, refresh, signIn: () => setOpen(true) }}>
      {children}
      {open && account && !account.signed_in && (
        <SignIn account={account} failed={failed} onClose={close} onDone={refresh} />
      )}
    </AccountContext.Provider>
  );
}

interface SignInProps {
  account: Account;
  failed: boolean;
  onClose: () => void;
  onDone: () => Promise<void>;
}

function SignIn({ account, failed, onClose, onDone }: SignInProps) {
  const w = useWords();
  const { lang } = useLang();
  const dialog = useRef<HTMLDialogElement>(null);
  const [email, setEmail] = useState("");
  const [token, setToken] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(failed ? "provider" : null);

  useEffect(() => {
    const el = dialog.current;
    if (!el || el.open) return;
    el.showModal();
    happened("signin", account.free_left === 0 ? "opened_used_up" : "opened");
  }, []);

  async function run(step: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await step();
    } catch (e) {
      setError(e instanceof ApiError && e.message in w.errors ? e.message : "other");
      setCode("");
    } finally {
      setBusy(false);
    }
  }

  function requestCode(event: FormEvent) {
    event.preventDefault();
    void run(async () => setToken((await sendCode(email.trim(), lang)).token));
  }

  const verify = (entered: string) =>
    run(async () => {
      await verifyCode(token!, entered);
      onClose();
      await onDone();
    });

  // The sixth digit, typed, pasted or filled in by the phone, signs in.
  function typed(value: string) {
    const digits = value.replace(/\D/g, "").slice(0, 6);
    setCode(digits);
    if (digits.length === 6) void verify(digits);
  }

  const conversation = new URLSearchParams(window.location.search).get("c");
  const back = conversation ? `?c=${encodeURIComponent(conversation)}` : "";
  return (
    <dialog ref={dialog} className="sign-in" aria-labelledby="sign-in-title" onClose={onClose}>
      <button type="button" className="sign-in-close" aria-label={w.close} onClick={onClose}>
        ×
      </button>
      <h2 id="sign-in-title">{w.title}</h2>
      <p>{account.free_left === 0 && account.free_questions ? w.usedUp(account.free_questions) : w.intro}</p>
      {token ? (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void verify(code);
          }}
        >
          <p>{w.sent(email.trim())}</p>
          <label htmlFor="sign-in-code">{w.code}</label>
          <input
            id="sign-in-code"
            className="sign-in-code"
            value={code}
            onChange={(e) => typed(e.target.value)}
            inputMode="numeric"
            autoComplete="one-time-code"
            autoFocus
          />
          <button type="submit" disabled={busy || code.length !== 6}>
            {w.confirm}
          </button>
          <button
            type="button"
            className="sign-in-link"
            onClick={() => {
              setToken(null);
              setCode("");
              setError(null);
            }}
          >
            {w.otherEmail}
          </button>
        </form>
      ) : (
        <>
          {account.providers.map((name) => (
            <a key={name} className="sign-in-provider" href={`/api/auth/${name}${back}`}>
              {w.with(PROVIDERS[name])}
            </a>
          ))}
          {account.email_codes && (
            <>
              {account.providers.length > 0 && <p className="sign-in-or">{w.or}</p>}
              <form onSubmit={requestCode}>
                <label htmlFor="sign-in-email">{w.email}</label>
                <input
                  id="sign-in-email"
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  autoComplete="email"
                  maxLength={254}
                  required
                />
                <button type="submit" disabled={busy}>
                  {w.send}
                </button>
              </form>
            </>
          )}
        </>
      )}
      {error && (
        <p role="alert" className="sign-in-error">
          {w.errors[error]}
        </p>
      )}
      <p className="sign-in-privacy">{w.privacy}</p>
    </dialog>
  );
}

// A display hint only. Skip titles, shared mailboxes and opaque handles.
function accountHint(email: string | null) {
  const local = email?.split("@")[0].split("+")[0] ?? "";
  const parts = local.split(/[._-]/);
  const first = parts[0];
  const initials = parts.filter(part => /^\p{L}/u.test(part)).slice(0, 2)
    .map(part => part[0]).join("").toUpperCase();
  const plausible = /^[a-ząčęėįšųūž]{3,15}$/iu.test(first)
    && /[aeiouyąęėįųū]/i.test(first)
    && !/^(mrs|miss|prof|admin|info|support|hello|contact|office|team|mail|test|user|labas|pagalba|kontaktai|noreply)$/i.test(first);
  return { initials, name: plausible ? first[0].toUpperCase() + first.slice(1).toLowerCase() : null };
}

/** The header's button: signs in, or opens what can be done with the account.
 * Nothing where no sign-in is set up. */
export function AccountButton() {
  const w = useWords();
  const { account, refresh, signIn } = useAccount();
  const menu = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    const onPointer = (e: PointerEvent) => {
      if (menu.current?.open && !menu.current.contains(e.target as Node | null)) {
        menu.current.open = false;
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && menu.current?.open) {
        menu.current.open = false;
        menu.current.querySelector("summary")?.focus();
      }
    };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, []);
  if (!account) return null;
  if (!account.signed_in) {
    if (!account.email_codes && !account.providers.length) return null;
    return (
      <button type="button" className="account-button" onClick={signIn}>
        {w.signIn}
      </button>
    );
  }
  const { initials, name } = accountHint(account.email);
  const label = name && w === en ? `Hi, ${name}` : name ?? w.noEmail;
  return (
    <details ref={menu} className="account-menu">
      <summary className="account-button" aria-label={`${w.account} · ${name ? w.signedInAs + " " + name : w.noEmail}`}>
        <span className="account-avatar" aria-hidden="true">{initials || "✓"}</span>
        <span className="account-label">{label}</span>
        <svg width="12" height="12" viewBox="0 0 12 12" fill="none" aria-hidden="true">
          <path d="m2 4 4 4 4-4" stroke="currentColor" strokeWidth="1.6" />
        </svg>
      </summary>
      <div>
        <p>{account.email ? `${w.signedInAs} ${account.email}` : w.noEmail}</p>
        {account.is_admin && <a href="?p=admin">{w.stats}</a>}
        {(account.is_admin || account.is_reviewer) && <a href="?p=review">{w.review}</a>}
        <button type="button" onClick={() => void logOut().finally(refresh)}>
          {w.signOut}
        </button>
        <button
          type="button"
          onClick={() => {
            void confirmed(w.removeSure, w.remove, w.cancel).then((yes) => {
              if (yes) void deleteAccount().finally(refresh);
            });
          }}
        >
          {w.remove}
        </button>
      </div>
    </details>
  );
}

/** How many questions are left without an account; nothing when signed in. */
export function FreeLeft() {
  const w = useWords();
  const { account } = useAccount();
  return account?.free_left == null ? null : (
    <p className="text-xs" data-free-left="">
      {w.left(account.free_left)}
    </p>
  );
}
