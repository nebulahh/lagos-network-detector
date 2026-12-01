# Visual style

`static/css/style.css` contains the design tokens and component rules.

## Layout

1. Support screens from 320 pixels wide. Use a broad working area on desktop and a narrow reading column for long text.
2. Use a 16 pixel page gutter on small screens and 24 pixels on larger screens.
3. Keep buttons and inputs at least 48 pixels high.
4. Do not add maps, carousels, decorative photos or external fonts.

The home page pairs the purpose and area check on wide screens. Stack them on phones. Keep evidence next to the result that it supports. Give the operator view room for its tables.

## Colour

Use the CSS variables in `style.css` for page background, surfaces, text, accent, warning, danger and focus states. Support the system light and dark appearance.

Never use colour alone to convey risk. Add a label. Do not show green as proof of good coverage. It can mean only low reported risk.

## Type

Use the system font. Body text must be at least 16 pixels. Supporting text must stay readable. Inputs must be at least 16 pixels. Use short sentence case headings.

## Components

1. Keep the header compact and links easy to tap.
2. Use clear labels for carrier, issue, area and time choices.
3. Keep the main action visible on the report form.
4. Show the risk, evidence count, latest report and confidence together.
5. Put tower details behind a disclosure control.
6. Label demo data on every page and result.
7. Show errors in plain language next to the relevant action.
8. Keep branding in the header. Use the footer for links and source notes.

## Accessibility

Use semantic headings, labels and buttons. Keep focus visible. Maintain WCAG AA contrast for text. Do not require colour, location access or animation to use the service.
