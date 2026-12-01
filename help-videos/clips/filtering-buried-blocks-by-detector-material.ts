import { LEEDS, type Clip } from "../lib/clip.ts";
import { chip, collapseFilters, expandCategory, option, popover, resultCount, TRIGS_V2 } from "../lib/trigsV2.ts";

export const clip: Clip = {
  id: "filtering-buried-blocks-by-detector-material",
  path: TRIGS_V2,
  geolocation: LEEDS,
  async run(d) {
    const page = d.page;

    await d.caption("Type: start from none, then add Buried Block", 300);
    await d.click(chip(page, "Type"));
    await d.click(popover(page, "Type").getByRole("button", { name: "None", exact: true }));
    await d.click(expandCategory(page, "Survey mark"));
    await d.click(option(page, "Type", "Buried Block"));
    await d.click(chip(page, "Type"));
    await d.settle();
    const total = (await resultCount(page).innerText()).trim();

    await d.caption("A new Detector material filter appears", 300);
    await d.highlight(chip(page, "Detector material"), 2200);

    await d.caption("Pick the material you're looking for", 300);
    await d.click(chip(page, "Detector material"));
    await d.click(popover(page, "Detector material").getByRole("button", { name: "None", exact: true }));
    await d.click(option(page, "Detector material", "Concrete ring"));
    await d.click(chip(page, "Detector material"));
    await d.settle();
    if (d.mobile) await collapseFilters(d);

    const count = (await resultCount(page).innerText()).trim();
    if (count === "0") throw new Error("No concrete-ring buried blocks - check the data before publishing");
    await d.hover(resultCount(page), 200);
    await d.caption(`${count} buried blocks with a concrete ring`, 300);
    await d.highlight(resultCount(page), 2200);
    await d.caption(`So far, material is recorded for only a few of the ${total} buried blocks`, 3000);
    await d.hideCaption();
  },
};
