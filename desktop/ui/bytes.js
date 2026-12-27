// The preview, library and file picker share the same binary units.
window.gtdSize = function (bytes, decimals = 1) {
  const units = ["B", "KiB", "MiB", "GiB", "TiB"];
  let unit = 0;
  while (bytes >= 1024 && unit < units.length - 1) {
    bytes /= 1024;
    unit++;
  }
  return bytes.toFixed(unit ? decimals : 0) + "\u00a0" + units[unit];
};
