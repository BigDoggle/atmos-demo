import { createServer, request } from "node:http";
import { unlink } from "node:fs/promises";
import { pathToFileURL } from "node:url";

const socketPath = "/sandbox-ipc/worker.sock";
export function sandbox(op, data) {
  return new Promise((resolve, reject) => {
    const req = request(
      {
        socketPath,
        path: "/" + op,
        method: "POST",
        signal: AbortSignal.timeout(90000),
      },
      (res) => {
        let body = "";
        res.setEncoding("utf8");
        res.on("data", (chunk) => (body += chunk));
        res.on("end", () => {
          try {
            const value = JSON.parse(body);
            if (res.statusCode !== 200) throw Error(value.error);
            resolve(value);
          } catch (e) {
            reject(e);
          }
        });
        res.on("error", reject);
      },
    );
    req.on("error", reject);
    req.end(JSON.stringify(data));
  });
}

async function inspect({ assets, viewport, steps, thumbnail = false }) {
  const { chromium } = await import("playwright-core");
  const browser = await chromium.launch({
    executablePath: "/usr/bin/chromium",
    timeout: 12000,
    args: ["--disable-dev-shm-usage", "--renderer-process-limit=2"],
  });
  const results = [];
  try {
    const context = await browser.newContext({
      viewport:
        viewport === "mobile"
          ? { width: 390, height: 844 }
          : { width: 1280, height: 800 },
      serviceWorkers: "block",
      deviceScaleFactor: thumbnail ? 0.25 : 1,
    });
    const origin = "https://work.test";
    // 只向浏览器提供这个已保存版本的三个文件，隔离容器没有网络接口可用于访问外部服务。
    await context.route("**/*", (route) => {
      const url = new URL(route.request().url());
      const asset =
        url.origin === origin &&
        {
          "/index.html": ["text/html", assets.html],
          "/app.js": ["text/javascript", assets.js],
          "/app.css": ["text/css", assets.css],
        }[url.pathname];
      return asset
        ? route.fulfill({
            contentType: asset[0],
            body: asset[1],
            headers: {
              "Content-Security-Policy":
                "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'",
            },
          })
        : route.abort();
    });
    const page = await context.newPage();
    page.setDefaultTimeout(3500);
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message.slice(0, 250)));
    await page.goto(origin + "/index.html");
    let failure = "";
    try {
      await page.locator("#root > *").first().waitFor({ state: "visible" });
      for (const step of steps) {
        if (step.action === "click")
          await page
            .getByRole("button", { name: step.target, exact: true })
            .click();
        else if (step.action === "fill")
          await page
            .getByRole("textbox", { name: step.target, exact: true })
            .fill(step.value || "");
        else if (step.action === "text")
          await page
            .getByText(step.target, { exact: true })
            .first()
            .waitFor({ state: "visible" });
        else if (step.action === "reload") await page.reload();
        else throw Error("未知检查操作");
        results.push({ action: step.action, target: step.target, ok: true });
      }
    } catch (e) {
      failure = e.message.split("\n")[0].slice(0, 350);
    }
    const image = await page.screenshot({
      type: "jpeg",
      quality: 65,
      timeout: 6000,
    });
    return {
      ok: !failure && !errors.length,
      steps,
      results,
      failure,
      errors,
      image: image.toString("base64"),
    };
  } finally {
    await browser.close();
  }
}

if (
  process.argv[1] &&
  import.meta.url === pathToFileURL(process.argv[1]).href
) {
  await unlink(socketPath).catch((e) => {
    if (e.code !== "ENOENT") throw e;
  });
  const { compile } = await import("./build.mjs");
  let available = Promise.resolve();
  createServer(async (req, res) => {
    try {
      if (req.method === "POST" && req.url === "/health") {
        res.writeHead(200).end('{"ready":true}');
        return;
      }
      if (req.method !== "POST" || !["/build", "/inspect"].includes(req.url)) {
        res.writeHead(404).end();
        return;
      }
      let body = "";
      for await (const chunk of req) {
        body += chunk.toString("binary");
        if (body.length > 3_000_000) throw Error("作品过大");
      }
      const input = JSON.parse(Buffer.from(body, "binary").toString("utf8"));
      // Pi 可并发发出两个视口的检查。小规格主机只同时启动一个 Chromium。
      const operation = available.then(() =>
        req.url === "/build" ? compile(input.files) : inspect(input),
      );
      available = operation.catch(() => {});
      const output = await operation;
      res
        .writeHead(200, { "Content-Type": "application/json" })
        .end(JSON.stringify(output));
    } catch (e) {
      res
        .writeHead(422)
        .end(JSON.stringify({ error: e.message.slice(0, 2200) }));
    }
  }).listen(socketPath);
}
