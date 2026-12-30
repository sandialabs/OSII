import { createContext, useContext, useLayoutEffect, useState, type ReactNode } from "react";
import { useLocation } from "react-router-dom";
import { libraryId } from "../api/librarySession";

type Bookmark = {
  library?: string;
  url: string;
  item: string;
  top: number;
  scrollY: number;
  fields: Record<string, unknown>;
};

const Visit = createContext<{
  saved?: Bookmark;
  fields: Bookmark["fields"];
} | null>(null);

function itemElement(id: string) {
  return document.querySelector<HTMLElement>(`[data-list-item="${CSS.escape(id)}"]`);
}

// Keep each visit independent, even when two history entries have the same URL.
// Only store view settings and page counts. The catalog stays in the query cache.
export function ListHistory({ children }: { children: ReactNode }) {
  const location = useLocation();
  const [visit] = useState(() => {
    const bookmark: Bookmark | undefined = history.state?.osiiList ?? location.state?.returnList;
    const saved = bookmark && bookmark.library === libraryId() && bookmark.url === location.pathname + location.search
      ? bookmark : undefined;
    return { saved, fields: {} };
  });
  useLayoutEffect(() => {
    if (visit.saved) return restorePosition(visit.saved);
  }, [visit]);
  return <Visit.Provider value={visit}>{children}</Visit.Provider>;
}

export function useSaveList() {
  const visit = useContext(Visit);
  const location = useLocation();
  return (item: string) => {
    if (!visit) return;
    const bookmark: Bookmark = {
      library: libraryId(), url: location.pathname + location.search,
      item, top: itemElement(item)?.getBoundingClientRect().top ?? 0,
      scrollY: window.scrollY, fields: { ...visit.fields },
    };
    // Browser Back reads the original entry. A breadcrumb creates a new entry
    // and carries the same bookmark in React Router's link state.
    try {
      history.replaceState({ ...history.state, osiiList: bookmark }, "");
      return bookmark;
    } catch {
      // A browser history limit must never prevent opening a document.
      return undefined;
    }
  };
}

export function useListField<T>(key: string | undefined, value: T) {
  const visit = useContext(Visit);
  useLayoutEffect(() => {
    if (!visit || !key) return;
    visit.fields[key] = value;
    return () => { delete visit.fields[key]; };
  }, [visit, key, value]);
  return key ? visit?.saved?.fields[key] as T | undefined : undefined;
}

export function useListState<T>(key: string | undefined, initial: T) {
  const visit = useContext(Visit);
  const state = useState<T>(() => {
    const saved = key ? visit?.saved?.fields[key] : undefined;
    return saved === undefined ? initial : saved as T;
  });
  // A large tree can have thousands of untouched folder toggles.
  useListField(Object.is(state[0], initial) ? undefined : key, state[0]);
  return state;
}

function restorePosition(saved: Bookmark) {
  // Let async pages and previews settle. Follow the opened item if its
  // position changed, and never fight a person who has started scrolling.
  const events = new AbortController();
  const observer = new ResizeObserver(align);
  let deadline = window.setTimeout(stop, 30_000);
  function stop() {
    observer.disconnect();
    events.abort();
    window.clearTimeout(deadline);
  }
  function align() {
    const item = itemElement(saved.item);
    if (!item) {
      // Avoid scrolling into Load more while earlier pages are still arriving.
      if (document.documentElement.scrollHeight >= saved.scrollY + window.innerHeight) {
        window.scrollTo({ top: saved.scrollY, behavior: "instant" });
      }
      return;
    }
    const top = window.scrollY + item.getBoundingClientRect().top - saved.top;
    window.scrollTo({ top, behavior: "instant" });
    item.focus({ preventScroll: true });
    window.clearTimeout(deadline);
    deadline = window.setTimeout(stop, 500);
  }
  for (const type of ["wheel", "touchstart", "pointerdown", "keydown"]) {
    window.addEventListener(type, stop, { signal: events.signal, passive: true });
  }
  observer.observe(document.getElementById("workbench-content") ?? document.body);
  align();
  return stop;
}
