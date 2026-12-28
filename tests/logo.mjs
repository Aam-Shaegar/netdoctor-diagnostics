export async function makeLogo(page) {
  const encoded = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 120;
    canvas.height = 60;
    const context = canvas.getContext("2d");
    context.fillStyle = "#2358a9";
    context.fillRect(0, 0, 120, 60);
    context.fillStyle = "white";
    context.fillRect(45, 15, 30, 30);
    return canvas.toDataURL().split(",")[1];
  });
  return {
    name: "badge.png",
    mimeType: "image/png",
    buffer: Buffer.from(encoded, "base64"),
  };
}
