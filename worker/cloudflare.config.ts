import { bindings, defineConfig } from "cf/config";
import * as entrypoint from "./src/index.ts" with { type: "cf-worker" };

export default defineConfig({
  worker: {
    name: "gendigital-telegram-bot",
    entrypoint,
    compatibilityDate: "2026-12-23",
    observability: {
      enabled: true,
      traces: {
        enabled: true,
      },
    },
    env: {
      DB: bindings.d1({
        id: "9402e142-dbcd-441c-a620-6b035845ab47",
        name: "gendigital-telegram-bot-db",
      }),
      TELEGRAM_BOT_TOKEN: bindings.secret(),
      WEBHOOK_SECRET_TOKEN: bindings.secret(),
      BRAND_NAME: bindings.text("Gendigital.id"),
      WEBSITE_URL: bindings.text("https://gendigital-web.gendigital-id.workers.dev/"),
      CONTACT_TELEGRAM_URL: bindings.text("https://t.me/gendigital_id"),
      BUSINESS_HOURS_START: bindings.text("08:00"),
      BUSINESS_HOURS_END: bindings.text("20:00"),
      TIMEZONE: bindings.text("Asia/Jakarta"),
      ADMIN_IDS: bindings.text("9108197134"),
      ADMIN_NOTIFY_GROUP_ID: bindings.text(""),
      NOTIFY_ADMIN_ON_MESSAGE: bindings.text("true"),
      FALLBACK_COOLDOWN_SECONDS: bindings.text("90"),
      AI_ENABLED: bindings.text("false"),
      AI_MODEL: bindings.text("gpt-4o-mini"),
      AI_API_BASE_URL: bindings.text("https://api.openai.com/v1"),
    },
  },
});
