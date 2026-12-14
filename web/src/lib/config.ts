import "server-only";

/** Settings are read from the environment on use, so one build runs anywhere. */
function setting(name: string): string {
  const value = process.env[name];
  if (!value) throw new Error(`${name} is not set. See .env.example.`);
  return value.replace(/\/+$/, "");
}

export const apiUrl = () => setting("SUPPORTOPS_API_URL");
export const streamUrl = () => setting("SUPPORTOPS_STREAM_URL");
export const trustsForwardedFor = () => process.env.SUPPORTOPS_TRUST_FORWARDED_FOR === "true";
