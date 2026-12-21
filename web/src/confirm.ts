// A question asked in the page before something that cannot be undone. The browser's
// own confirm() is not used: an app's built-in browser may answer it with Cancel.
import "./publish.css";

/** Whether the person pressed `yes`. Cancel, Escape and leaving the page mean no. */
export function confirmed(question: string, yes: string, cancel = "Cancel"): Promise<boolean> {
  const dialog = document.createElement("dialog");
  dialog.className = "publish";
  dialog.setAttribute("aria-label", question);
  const text = document.createElement("p");
  text.textContent = question;
  const actions = document.createElement("div");
  actions.className = "publish-actions";
  const button = (label: string, value: string) => {
    const made = document.createElement("button");
    made.type = "button";
    made.textContent = label;
    made.onclick = () => dialog.close(value);
    return made;
  };
  const agree = button(yes, "yes");
  agree.classList.add("primary");
  actions.append(button(cancel, ""), agree); // Cancel comes first, so it has the focus
  dialog.append(text, actions);
  document.body.append(dialog);
  return new Promise((resolve) => {
    dialog.addEventListener("close", () => {
      dialog.remove();
      resolve(dialog.returnValue === "yes");
    });
    dialog.showModal();
  });
}
