import { LEEDS, type Clip } from "../lib/clip.ts";
import { chip, collapseFilters, resultCards, TRIGS_V2 } from "../lib/trigsV2.ts";

export const clip: Clip = {
  id: "nearest-trig",
  path: TRIGS_V2,
  geolocation: LEEDS,
  async run(d) {
    const page = d.page;

    await d.caption("The list starts from where you are, nearest first", 400);
    await d.hover(chip(page, "Centre on"), 200);
    await d.highlight(chip(page, "Centre on"), 1400);
    await d.hover(page.getByRole("button", { name: "Distance" }), 200);
    await d.highlight(page.getByRole("button", { name: "Distance" }), 1400);

    await d.caption("It shows pillars and FBMs to begin with - change that under Type", 300);
    await d.hover(chip(page, "Type"), 200);
    await d.highlight(chip(page, "Type"), 2400);

    if (d.mobile) {
      await d.caption("Tap any empty space to fold the filters away", 300);
      await collapseFilters(d);
    }

    const first = resultCards(page).first();
    const name = await first.getByRole("heading").innerText();
    await d.hover(first, 200);
    await d.caption(`Your nearest is ${name}`, 300);
    await d.highlight(first, 2000);

    await d.caption(`${d.mobile ? "Tap" : "Click"} it for directions, photos and logs`, 300);
    await d.click(first, 200);
    await d.settle();
    await d.pause(2400);
    await d.hideCaption();
  },
};
