export const codecs = { h264: "H.264", hevc: "HEVC", vp9: "VP9", av1: "AV1" };
export const limits = ["4320p", "2160p", "1440p", "1080p", "720p", "480p", "360p", "240p", "144p"];

export function outputSummary(profile, t) {
  return [profile?.quality || t("bestQuality"), codecs[profile?.codec]].filter(Boolean).join(" · ");
}

export function describeVariant(row, t) {
  const size = row.bytes ? "≈" + window.gtdSize(row.bytes) : t("unknownSize");
  const fps = row.fps ? Number(row.fps.toFixed(2)) + " fps" : "";
  return [row.resolution, fps, codecs[row.codec], size].filter(Boolean).join(" · ");
}
