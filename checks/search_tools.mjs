// 在 Agent 容器内运行，离线覆盖服务限流、来源格式和角色权限。
import assert from "node:assert/strict";
import { searchResults } from "./web-search.mjs";

const block = text => ({ content: [{ type: "text", text }] });
const item = (title, url) => "Title: " + title + "\nURL: " + url + "\nPublished: N/A\nAuthor: N/A\nHighlights:\n" + "文".repeat(1650);
const rows = searchResults(block([
  item("一", "https://example.org/one"), item("重复", "https://example.org/one"),
  item("忽略凭据网址", "https://user:password@example.org/"), item("二", "https://example.org/two"),
].join("\n\n---\n\n")));
assert.deepEqual(rows.map(r => r.title), ["一", "二"]);
assert.equal(rows[0].excerpt, "文".repeat(1600));
assert.deepEqual(searchResults(block("No results found.")), []);
assert.throws(() => searchResults(block("unexpected response")), /未返回可核验/);
assert.throws(() => searchResults({ ...block("429"), isError: true }), /限额/);
process.env.AGENT_WEB_SEARCH_ROLES = "mike, IRIS";
assert.deepEqual((await import("./capabilities.mjs?subset")).webSearchRoles, ["Mike", "Iris"]);
process.env.AGENT_WEB_SEARCH_ROLES = "none";
assert.deepEqual((await import("./capabilities.mjs?none")).webSearchRoles, []);
process.env.AGENT_WEB_SEARCH_ROLES = "unknown";
await assert.rejects(import("./capabilities.mjs?unknown"), /未知成员/);
console.log("PASS 搜索来源、失败反馈、角色搜索权限");
