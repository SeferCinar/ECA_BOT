import { MediaQuery } from "svelte/reactivity";

// The same widths are in the styles: 1000 and 759 px, unless the letters of the browser are larger
// than usual. Then everything on the page is, and there is less room for it.
const wide = new MediaQuery("min-width: 62.5em");
const phone = new MediaQuery("max-width: 47.4375em");

export const screen = {
  /** There is a column for the queue. Else it is under the page of the song. */
  get isWide() {
    return wide.current;
  },
  /** Tabs at the bottom instead of the menu, and the small player bar. */
  get isPhone() {
    return phone.current;
  },
};
