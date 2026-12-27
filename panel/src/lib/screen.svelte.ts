import { MediaQuery } from "svelte/reactivity";

// The same widths are in the styles.
const wide = new MediaQuery("min-width: 1000px");
const phone = new MediaQuery("max-width: 759px");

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
