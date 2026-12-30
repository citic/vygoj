// The frame of a table that sticks its headers and totals to the window while the page scrolls
// (.table_frame of courses.css). The frame scrolls the table sideways only while the table is
// wider than it (data-wide), and else it only clips its corners, so the parts of the table stick
// to the window in every browser. Chromium keeps the vertical clip of a frame that scrolls
// sideways, while Safari and Firefox turn it into hidden, which makes the frame scroll: there the
// parts stick to the frame (data-own-scroll), without the room of the header of the site nor the
// one of the side panel (site.css)
export default function fitFrame(frame, table) {
  frame.toggleAttribute('data-wide', table.offsetWidth > frame.clientWidth);
  frame.toggleAttribute('data-own-scroll', window.getComputedStyle(frame).overflowY === 'hidden');
}
