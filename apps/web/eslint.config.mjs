import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTypescript from "eslint-config-next/typescript";

// hẳn `next lint`, eslint-config-next@16 chỉ hỗ trợ ESLint CLI + flat config (yêu cầu
// là `eslint-config-next/core-web-vitals` + `eslint-config-next/typescript` (đã tự bọc
// sẵn typescript-eslint recommended, không cần @typescript-eslint/eslint-plugin +
export default defineConfig([
  ...nextVitals,
  ...nextTypescript,
  {
    rules: {
      "@typescript-eslint/no-explicit-any": "warn",
      "@typescript-eslint/no-unused-vars": ["warn", { argsIgnorePattern: "^_" }],
    },
  },
  globalIgnores([
    ".next/**",
    "out/**",
    "build/**",
    "next-env.d.ts",
  ]),
]);
