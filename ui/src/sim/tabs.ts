// The simulator's pages. The address after # names the page, and on the recordings page
// the open recording: #recordings/<id>. Sections of <main> list their pages in data-on;
// sim.css hides the others, so nothing stops working while its page is not shown.
export const TABS = ["live", "recognition", "recordings", "settings"] as const;
export type Tab = typeof TABS[number];
export interface Place { tab: Tab; item: string | null }

export function parsePlace(hash: string): Place {
  const [name, item] = hash.replace(/^#/, "").split("/");
  const tab = TABS.find((t) => t === name) ?? "live";
  return { tab, item: (tab === "recordings" && item) || null };
}

export const placeHash = (tab: Tab, item: string | null = null): string => `#${tab}${item === null ? "" : `/${item}`}`;

export const currentPlace = (): Place => parsePlace(location.hash);

export function goTo(tab: Tab, item: string | null = null): void {
  location.hash = placeHash(tab, item);
}

export function watchTabs(onChange: (place: Place) => void): void {
  let last: Place | null = null;
  const show = (): void => {
    const place = currentPlace(), item = place.item ?? (place.tab === "recordings" ? null : last?.item ?? null);
    document.body.dataset["tab"] = place.tab;
    for (const link of document.querySelectorAll<HTMLAnchorElement>("#tabs a")) {
      const tab = link.dataset["tab"] as Tab;
      if (tab === place.tab) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
      // from elsewhere, back to the recording that was open; on the page itself, to the list
      if (tab === "recordings") link.href = placeHash(tab, place.tab === "recordings" ? null : item);
    }
    if (last !== null && last.tab !== place.tab) window.scrollTo(0, 0);
    last = { tab: place.tab, item };
    onChange(place);
  };
  window.addEventListener("hashchange", show);
  show();
}
