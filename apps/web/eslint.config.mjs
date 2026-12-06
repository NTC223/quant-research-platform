import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTypescript from "eslint-config-next/typescript";

export default defineConfig([
  ...nextVitals,
  ...nextTypescript,
  {
    rules: {
      "@typescript-eslint/no-explicit-any": "warn",
      "@typescript-eslint/no-unused-vars": ["warn", { argsIgnorePattern: "^_" }],
    },
  },
  {
    files: [
      "src/app/alphas/_components/alpha-column-filters.tsx",
      "src/app/alphas/_components/alpha-select-columns.tsx",
      "src/app/simulate/page.tsx",
      "src/components/simulate/pnl-chart.tsx",
    ],
    rules: { "react-hooks/exhaustive-deps": "off" },
  },
  {
    files: [
      "src/app/community/community-markdown.tsx",
      "src/app/profile/account/basic-details/page.tsx",
      "src/components/learn/operator-detail-block.tsx",
    ],
    rules: { "@next/next/no-img-element": "off" },
  },
  globalIgnores([
    ".next/**",
    "out/**",
    "build/**",
    "next-env.d.ts",
  ]),
]);
