import { palettes, type Profile } from "./company";

export const initial: Profile = {
  format: "profile.v1",
  name: "",
  initials: "",
  palette: "teal",
  greeting: "",
  phone: "",
  hours: "",
  support_url: "",
  logo: null,
};

export async function readProfile(file: File): Promise<Profile> {
  const invalid = Error(
    "Нужен экспорт оформления NetDoctor в формате profile.v1, до 64 КБ.",
  );
  if (file.size > 65536) throw invalid;
  const data = new TextDecoder("utf-8", { fatal: true }).decode(
    await file.arrayBuffer(),
  );
  let value: unknown;
  try {
    value = JSON.parse(data);
  } catch {
    throw invalid;
  }
  return profileValue(value, invalid);
}

export function profileValue(value: unknown, invalid: Error): Profile {
  if (
    !value ||
    typeof value !== "object" ||
    Object.keys(value).sort().join() !== Object.keys(initial).sort().join()
  )
    throw invalid;
  const profile = value as Profile;
  if (
    profile.format !== "profile.v1" ||
    !Object.hasOwn(palettes, profile.palette) ||
    Object.entries(profile).some(
      ([k, v]) => k !== "logo" && typeof v !== "string",
    ) ||
    (profile.logo !== null &&
      (typeof profile.logo !== "string" ||
        !/^[a-zA-Z0-9+/]{49152}$/.test(profile.logo)))
  )
    throw invalid;
  return profile;
}

export async function readLogo(file: File) {
  const invalid = Error(
    "Выберите PNG или JPEG размером до 2 МБ и до 4096 пикселей по каждой стороне.",
  );
  if (!["image/png", "image/jpeg"].includes(file.type) || file.size > 2097152)
    throw invalid;
  const signature = new Uint8Array(await file.slice(0, 8).arrayBuffer());
  if (
    !(
      signature[0] === 137 &&
      signature[1] === 80 &&
      signature[2] === 78 &&
      signature[3] === 71
    ) &&
    !(signature[0] === 255 && signature[1] === 216 && signature[2] === 255)
  )
    throw invalid;
  const image = await createImageBitmap(file).catch(() => {
    throw invalid;
  });
  try {
    if (
      !image.width ||
      !image.height ||
      Math.max(image.width, image.height) > 4096
    )
      throw invalid;
    const c = document.createElement("canvas");
    c.width = c.height = 96;
    const context = c.getContext("2d");
    if (!context) throw Error("Браузер не смог обработать изображение.");
    const scale = 96 / Math.max(image.width, image.height);
    const w = scale * image.width,
      h = scale * image.height;
    context.imageSmoothingQuality = "high";
    context.drawImage(image, (96 - w) / 2, (96 - h) / 2, w, h);
    const pixels = context.getImageData(0, 0, 96, 96).data;
    let bytes = "";
    for (const byte of pixels) bytes += String.fromCharCode(byte);
    return btoa(bytes);
  } finally {
    image.close();
  }
}
