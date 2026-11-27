# Site styles

All pages extend [the shared layout](../templates/simple.jinja) and load [site.css](../static/css/site.css). It defines the page width, typography, focus styles, and reusable buttons and stacked forms. Use `stacked-form` for vertically arranged, labeled fields, `button-link` for links styled like buttons, and `text-button` for buttons styled like links.

[Korean utilities](../templates/korean/base.jinja) also load [korean.css](../static/css/korean.css) for the library, passage annotations, practice, and vocabulary. Keep page-specific rules there and use the shared color and control variables when the styles match.

Run `npm run build` after editing CSS or JavaScript. Commit the updated manifest and files in `static/versioned/` with the source changes. Flask serves the source files in debug mode and uses fingerprinted URLs in production.
