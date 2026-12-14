# Step 1 · Shared backdrop

The desktop comparison uses page 7 of [Talent Market Scout](<design/Talent Market Scout.pdf>). Rasterizing the 1080 × 675 point page at 96 dpi gives a 1440 × 900 reference. The [desktop capture](review/step-1/backdrop-1440.jpg) uses the same pixel dimensions and CSS viewport. Both show the full-density backdrop with an empty center.

The [mobile capture](review/step-1/backdrop-390.jpg) uses a 390 × 844 CSS viewport and the same output pixel dimensions. The supplied board defines desktop placement only. The mobile adaptation scales the tiles with viewport width and retains the edge anchors. The measured document size was 390 × 844.

## Visual checks

- Compared the full desktop views side by side. All ten motifs, the gradient stops, central haze, masked dots and vignette follow the reference. The browser capture looks slightly less saturated than the PDF rendering. The CSS uses the supplied color values.
- Compared a full-resolution crop of the west gold island. The first render had oversized glyphs. Applying the 8-unit font size directly to the reusable SVG text brought the letters inside the tiles with the intended margins. The final capture also includes the right-edge canopy’s one-column inset.
- Checked the composition at 390px. The peripheral motifs leave the center open, with no horizontal scrolling. The mobile capture records the responsive interpretation for review.
- All three supplied font families are bundled locally. The visible glyphs use Geist Mono. Screen copy, headline typography and glass panels have their own later checkpoints.
- The decorative layer is hidden from assistive technology and ignores pointer input. The reduced-motion stylesheet disables drift. The in-app browser reported no errors or warnings during the final captures.

The production build and strict TypeScript check passed.

final result: passed

# Step 2 · Reusable components

The review gallery brings component examples from pages 2–5 of the [design PDF](<design/Talent Market Scout.pdf>) together on one page. The comparison uses the full-density reference screens for chip and step styling and the brief board for chart styling. The gallery uses the calm backdrop.

| Review capture | CSS viewport | Full-page capture |
| --- | --- | --- |
| [Desktop](review/step-2/components-1440.jpg) | 1440 × 900 | 1440 × 1744 |
| [Mobile](review/step-2/components-390.jpg) | 390 × 844 | 390 × 2300 |

Both captures use one output pixel per CSS pixel. The screen references were rasterized at 1440 pixels wide for component comparisons. Mobile uses stacked panels, wrapping choices and shorter chart bars.

- Compared the selected, unselected and dashed chips, the three confidence levels, the step markers, the brand mark and the centered status pill. Typography uses the shared theme throughout. The gallery uses the reference's salary bins, median and interquartile range.
- Compared the histogram with a crop of the salary distribution board, including the peak, tail, middle band, axis and median marker. Each bin also appears in a screen-reader table.
- Moved the 36-cell progress example from a half-width card into a full-width panel after the first capture showed narrow glyph cells. Extended the gallery backdrop through the complete scrollable page and recaptured both sizes.
- Selecting a seniority chip updated its pressed state and the recap token. Pressing Space on the selected chip cleared the selection and restored “seniority · any”.
- Both layouts fit their available content width. The browser reported no warnings or errors. The active-step animation follows the reduced-motion preference. The production build and strict TypeScript check passed.

final result: passed
