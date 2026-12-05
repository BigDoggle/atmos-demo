export const roles = {
  Mike: "团队负责人", Emma: "产品经理", Bob: "架构师", Alex: "前端工程师",
  David: "数据分析师", Iris: "深度研究员", Sarah: "SEO 专员", Adrian: "广告专员",
};

export const thinkingLevel = process.env.AGENT_THINKING_LEVEL || "low";
if (!["low", "high", "max"].includes(thinkingLevel))
  throw Error("AGENT_THINKING_LEVEL 应为 low、high 或 max");

function searchRoles(setting) {
  const names = Object.keys(roles);
  if (setting.trim().toLowerCase() === "all") return names;
  if (!setting.trim() || setting.trim().toLowerCase() === "none") return [];
  const requested = setting.split(",").map(s => s.trim().toLowerCase());
  if (requested.some(s => !names.some(name => name.toLowerCase() === s)))
    throw Error("AGENT_WEB_SEARCH_ROLES 包含未知成员");
  return names.filter(name => requested.includes(name.toLowerCase()));
}

export const webSearchRoles = searchRoles(process.env.AGENT_WEB_SEARCH_ROLES ?? "all");
