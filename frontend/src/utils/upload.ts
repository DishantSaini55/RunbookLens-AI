export const UPLOAD_TYPES = ["pdf", "docx", "txt", "md", "csv", "xlsx"] as const;
export const EXTENSIONS: readonly string[] = [...UPLOAD_TYPES, "markdown"];
export const MAX_FILES = 20;

/** Early feedback only. The server validates every file again, including its content. */
export function checkFiles<F extends { name: string; size: number }>(files: F[], maxMb?: number) {
  const accepted: F[] = [];
  const rejected: { name: string; reason: string }[] = [];
  for (const file of files) {
    const extension = file.name.split(".").at(-1)?.toLowerCase() ?? "";
    if (!EXTENSIONS.includes(extension)) {
      rejected.push({ name: file.name, reason: "This file type is not supported." });
    } else if (file.size === 0) {
      rejected.push({ name: file.name, reason: "The file is empty." });
    } else if (maxMb && file.size > maxMb * 1024 ** 2) {
      rejected.push({ name: file.name, reason: `The file is larger than ${maxMb} MB.` });
    } else if (accepted.length >= MAX_FILES) {
      rejected.push({ name: file.name, reason: `Upload at most ${MAX_FILES} files at once.` });
    } else {
      accepted.push(file);
    }
  }
  return { accepted, rejected };
}
