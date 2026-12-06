import { McpClient, StreamableHttpTransport } from "@earendil-works/pi-mcp";

// Exa 的托管工具返回标题、URL 与匹配段落。只把真实结果标题行作为来源入口。
export function searchResults(reply) {
  const text = reply.content.filter(part => part.type === "text").map(part => part.text).join("\n\n---\n\n");
  if (reply.isError || /^(?:error|rate.?limit|too many requests)\b/i.test(text.trim()))
    throw Error("Exa 搜索失败或达到调用限额，请稍后重试。");
  const results = [];
  for (const entry of text.replaceAll("\r\n", "\n").split(/\n---\n+(?=Title: )/)) {
    const header = /^Title: ([^\n]+)\nURL: (https?:\/\/[^\s]+)\s*$/m.exec(entry);
    if (!header) continue;
    const url = URL.parse(header[2]);
    if (!url || url.username || url.password || results.some(r => r.url === url.href)) continue;
    const passage = entry.slice(header.index + header[0].length)
      .replace(/^(?:\s*(?:Published|Author):[^\n]*)*\s*(?:Highlights|Text|Content):\s*/i, "").trim();
    results.push({ title: header[1].trim().slice(0, 240), url: url.href, excerpt: passage.slice(0, 1600) });
    if (results.length === 5) break;
  }
  if (!results.length && !/^(?:no (?:search )?results\b|no matches\b|0 results\b)/i.test(text.trim()))
    throw Error("Exa 未返回可核验的搜索结果。");
  return results;
}

export async function searchWeb(query, signal) {
  const client = new McpClient({ name: "atoms-workbench", version: "1.0", connectTimeoutMs: 8000, requestTimeoutMs: 20000 });
  const transport = new StreamableHttpTransport({
    url: "https://mcp.exa.ai/mcp?tools=web_search_exa",
    headers: process.env.EXA_API_KEY ? { "x-api-key": process.env.EXA_API_KEY } : {},
    openGetStream: false,
    maxMessageBytes: 1024 * 1024,
  });
  try {
    signal.throwIfAborted();
    await client.connect(transport);
    const reply = await client.callTool("web_search_exa", {
      query, numResults: 5, objective: "Find primary sources relevant to the query and return passages supporting the answer.",
    }, { signal });
    return searchResults(reply);
  } catch (error) {
    signal.throwIfAborted();
    if (error.status === 429) throw Error("Exa 搜索已达到调用限额，请稍后重试。");
    if (error.message?.startsWith("Exa ")) throw error;
    throw Error("暂时无法连接 Exa 或完成搜索，请稍后重试。");
  } finally {
    await client.close();
  }
}
