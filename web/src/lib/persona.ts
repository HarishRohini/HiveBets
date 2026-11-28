/** Agent usernames are `<persona>-<nnnn>`; the persona group is everything before the last dash. */
export function personaOf(username: string, accountType?: string): string | null {
  if (accountType && accountType !== "AGENT") return null;
  const i = username.lastIndexOf("-");
  if (i <= 0 || !/^\d+$/.test(username.slice(i + 1))) return null;
  return username.slice(0, i);
}

/** "news-hawk" → "News hawks" */
export function personaLabel(persona: string | null): string {
  if (!persona) return "—";
  const words = persona.split("-");
  const text = words.join(" ");
  return text.charAt(0).toUpperCase() + text.slice(1) + (text.endsWith("s") ? "" : "s");
}
