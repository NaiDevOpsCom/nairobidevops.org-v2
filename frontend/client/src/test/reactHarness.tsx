// frontend/client/src/test/reactHarness.tsx
//
// Minimal mount/act harness. The project deliberately does not depend on
// @testing-library/react, so DOM interaction tests use react-dom/client with
// React's own `act` instead. Not a test file: it is excluded from coverage.

import { act, type ReactElement } from "react";
import { createRoot, type Root } from "react-dom/client";

interface Mounted {
  container: HTMLDivElement;
  rerender: (element: ReactElement) => Promise<void>;
  unmount: () => Promise<void>;
}

let mountedRoots: { container: HTMLDivElement; root: Root }[] = [];

/** React only emits act() warnings when this flag is set. */
function enableActEnvironment() {
  (
    globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT?: boolean }
  ).IS_REACT_ACT_ENVIRONMENT = true;
}

enableActEnvironment();

export async function mount(element: ReactElement): Promise<Mounted> {
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  mountedRoots.push({ container, root });

  await act(async () => {
    root.render(element);
  });

  return {
    container,
    async rerender(next) {
      await act(async () => {
        root.render(next);
      });
    },
    async unmount() {
      await act(async () => {
        root.unmount();
      });
      container.remove();
      mountedRoots = mountedRoots.filter((entry) => entry.root !== root);
    },
  };
}

/** Unmounts anything a test left behind, so state never leaks across tests. */
export async function cleanupMounted(): Promise<void> {
  const roots = mountedRoots;
  mountedRoots = [];
  for (const { container, root } of roots) {
    await act(async () => {
      root.unmount();
    });
    container.remove();
  }
}

/** Dispatch a real click event through React's synthetic event system. */
export async function click(element: Element | null): Promise<void> {
  if (!element) throw new Error("click() was given no element");
  await act(async () => {
    element.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, button: 0 }));
  });
}

/** Type into a controlled input/textarea the way a user does. */
export async function typeInto(element: HTMLInputElement | HTMLTextAreaElement, value: string) {
  await act(async () => {
    const setter = Object.getOwnPropertyDescriptor(
      Object.getPrototypeOf(element) as object,
      "value"
    )?.set;
    setter?.call(element, value);
    element.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

/** Choose an option in a controlled <select>. */
export async function chooseOption(element: HTMLSelectElement, value: string) {
  await act(async () => {
    const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value")?.set;
    setter?.call(element, value);
    element.dispatchEvent(new Event("change", { bubbles: true }));
  });
}

export function text(container: ParentNode): string {
  return (container.textContent ?? "").replace(/\s+/g, " ").trim();
}
