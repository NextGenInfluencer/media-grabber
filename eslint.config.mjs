// ESLint flat config for the inline <script> blocks of templates/*.html.
// tools/extract_inline_js.py writes them to build/inline-js/ (line numbers match the
// templates). The scripts in static/ are checked as they are. The goal is catching undefined identifiers such as a missing helper.
import { readdirSync, readFileSync } from "node:fs";
import globals from "globals";

// The scripts in static/ are loaded one after another and use what the others define at their outermost level.
const shared = Object.fromEntries(readdirSync("static").filter((name) => name.endsWith(".js")).flatMap((name) =>
  [...readFileSync(`static/${name}`, "utf8").matchAll(/^(?:const|let|var|class|(?:async )?function)\s+(\w+)/gm)].map((found) => [found[1], "readonly"])));

// From static/i18n.js.
const texts = { T: "readonly", Tn: "readonly", translateMessage: "readonly", APP_LOCALE: "readonly" };

export default [
  {
    files: ["static/*.js"],
    languageOptions: { ecmaVersion: 2024, sourceType: "script", globals: { ...globals.browser, ...texts, ...shared,
      // From templates/index.html.
      parseTimeToSec: "readonly", generateUUID: "readonly", module: "writable", require: "readonly" } },
    rules: { "no-undef": "error" },
  },
  {
    files: ["build/inline-js/**/*.js"],
    languageOptions: {
      ecmaVersion: 2024,
      sourceType: "script",
      globals: {
        ...globals.browser,
        ...texts,
      },
    },
    linterOptions: {
      reportUnusedDisableDirectives: "error",
    },
    rules: {
      "no-undef": "error",
    },
  },
];
