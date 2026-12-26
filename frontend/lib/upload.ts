/** Client-side upload pre-checks (kept pure so they are easy to test). */

export const ACCEPT = ".pdf,.jpg,.jpeg,.png,.tif,.tiff,.xlsx,.xls,.csv";
export const ACCEPTED_EXTENSIONS = ACCEPT.split(",");

export function fileExtension(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot === -1 ? "" : name.slice(dot).toLowerCase();
}

/** Returns a human-readable rejection reason, or null when the file may be uploaded. */
export function precheckFile(
  file: { name: string; size: number },
  maxMb: number,
): string | null {
  const extension = fileExtension(file.name);
  if (!extension || !ACCEPTED_EXTENSIONS.includes(extension)) {
    return `Unsupported extension ${extension || "(none)"}`;
  }
  if (file.size === 0) return "File is empty";
  if (file.size > maxMb * 1024 * 1024) return `Larger than ${maxMb} MB`;
  return null;
}
