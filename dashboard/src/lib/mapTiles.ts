/**
 * Basemap tiles — one resolver for every map in the app.
 *
 * The dashboard is dark-first, so the basemap has to be dark too. It previously
 * hardcoded light OpenStreetMap in two separate components, which is why the map
 * glared white out of an almost-black UI. Resolution order:
 *
 *   1. NEXT_PUBLIC_MAP_TILE_URL  — explicit override, used verbatim
 *   2. MapTiler dark-matter      — when NEXT_PUBLIC_MAPTILER_KEY is set at build time
 *   3. OpenStreetMap + a CSS filter (no key required) — keeps OSM's full street
 *      detail and place labels at every zoom, inverted to suit the dark UI
 *
 * Both map components import from here so they cannot drift apart again.
 */

const MAPTILER_KEY = process.env.NEXT_PUBLIC_MAPTILER_KEY || '';
const EXPLICIT_URL = process.env.NEXT_PUBLIC_MAP_TILE_URL || '';

const OSM_URL = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
const OSM_ATTRIBUTION =
  '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';

const MAPTILER_DARK_URL = `https://api.maptiler.com/maps/dark-matter/{z}/{x}/{y}.png?key=${MAPTILER_KEY}`;
const MAPTILER_ATTRIBUTION =
  `&copy; <a href="https://www.maptiler.com/copyright/">MapTiler</a> ${OSM_ATTRIBUTION}`;

export interface Basemap {
  url: string;
  attribution: string;
  /**
   * True when the provider serves light tiles that must be inverted to sit on
   * the dark UI. Only the no-key OpenStreetMap fallback needs this — MapTiler
   * dark-matter and any explicit override are taken as provided.
   */
  darken: boolean;
  /** Highest zoom the provider serves natively; Leaflet upsamples beyond it. */
  maxNativeZoom: number;
}

export const BASEMAP: Basemap = (() => {
  if (EXPLICIT_URL) {
    return { url: EXPLICIT_URL, attribution: '', darken: false, maxNativeZoom: 19 };
  }
  if (MAPTILER_KEY) {
    return {
      url: MAPTILER_DARK_URL,
      attribution: MAPTILER_ATTRIBUTION,
      darken: false,
      maxNativeZoom: 20,
    };
  }
  return {
    url: OSM_URL,
    attribution: OSM_ATTRIBUTION,
    darken: true,
    maxNativeZoom: 19,
  };
})();

/** Class applied to the tile pane when the basemap must be inverted for the dark UI. */
export const DARK_TILE_CLASS = 'mag-dark-tiles';
