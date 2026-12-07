$ErrorActionPreference = "Stop"

$launcherRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectRoot = Split-Path -Parent $launcherRoot
$sourcePath = Join-Path $projectRoot "digital-human\avatars\deepfish.png"
$iconPath = Join-Path $launcherRoot "digital-human.ico"
$previewPath = Join-Path $launcherRoot "digital-human-preview.png"

if ($PSVersionTable.PSEdition -ne "Desktop") {
    $windowsPowerShell = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
    & $windowsPowerShell -NoProfile -ExecutionPolicy Bypass -File $MyInvocation.MyCommand.Path
    exit $LASTEXITCODE
}

if (-not (Test-Path -LiteralPath $sourcePath)) {
    throw "Icon source not found: $sourcePath"
}

$source = @'
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;

public static class DigitalHumanIconBuilder
{
    public static void Build(string sourcePath, string iconPath, string previewPath)
    {
        using (Bitmap original = new Bitmap(sourcePath))
        {
            Rectangle crop = new Rectangle(80, 15, 690, 690);
            using (Bitmap cropped = original.Clone(crop, PixelFormat.Format32bppArgb))
            {
                RemoveBorderWhite(cropped);
                Rectangle content = FindContent(cropped);
                if (content.Width <= 0 || content.Height <= 0)
                    throw new InvalidOperationException("No visible icon content found.");

                using (Bitmap master = new Bitmap(512, 512, PixelFormat.Format32bppArgb))
                using (Graphics graphics = Graphics.FromImage(master))
                {
                    graphics.Clear(Color.Transparent);
                    graphics.CompositingMode = CompositingMode.SourceOver;
                    graphics.CompositingQuality = CompositingQuality.HighQuality;
                    graphics.InterpolationMode = InterpolationMode.HighQualityBicubic;
                    graphics.SmoothingMode = SmoothingMode.HighQuality;
                    graphics.PixelOffsetMode = PixelOffsetMode.HighQuality;

                    int target = 474;
                    float scale = Math.Min((float)target / content.Width, (float)target / content.Height);
                    int width = Math.Max(1, (int)Math.Round(content.Width * scale));
                    int height = Math.Max(1, (int)Math.Round(content.Height * scale));
                    int x = (512 - width) / 2;
                    int y = (512 - height) / 2;
                    graphics.DrawImage(cropped, new Rectangle(x, y, width, height), content, GraphicsUnit.Pixel);
                    master.Save(previewPath, ImageFormat.Png);
                    WriteIco(master, iconPath);
                }
            }
        }
    }

    private static void RemoveBorderWhite(Bitmap bitmap)
    {
        int width = bitmap.Width;
        int height = bitmap.Height;
        bool[] visited = new bool[width * height];
        Queue<int> queue = new Queue<int>();

        for (int x = 0; x < width; x++)
        {
            EnqueueIfWhite(bitmap, x, 0, width, visited, queue);
            EnqueueIfWhite(bitmap, x, height - 1, width, visited, queue);
        }
        for (int y = 0; y < height; y++)
        {
            EnqueueIfWhite(bitmap, 0, y, width, visited, queue);
            EnqueueIfWhite(bitmap, width - 1, y, width, visited, queue);
        }

        while (queue.Count > 0)
        {
            int index = queue.Dequeue();
            int x = index % width;
            int y = index / width;
            SetTransparent(bitmap, x, y);
            EnqueueIfWhite(bitmap, x - 1, y, width, visited, queue);
            EnqueueIfWhite(bitmap, x + 1, y, width, visited, queue);
            EnqueueIfWhite(bitmap, x, y - 1, width, visited, queue);
            EnqueueIfWhite(bitmap, x, y + 1, width, visited, queue);
        }
    }

    private static void EnqueueIfWhite(
        Bitmap bitmap,
        int x,
        int y,
        int width,
        bool[] visited,
        Queue<int> queue
    )
    {
        if (x < 0 || y < 0 || x >= width || y >= bitmap.Height)
            return;
        int index = y * width + x;
        if (visited[index])
            return;
        visited[index] = true;
        Color color = bitmap.GetPixel(x, y);
        if (color.A > 0 && color.R >= 247 && color.G >= 247 && color.B >= 247)
            queue.Enqueue(index);
    }

    private static void SetTransparent(Bitmap bitmap, int x, int y)
    {
        bitmap.SetPixel(x, y, Color.Transparent);
    }

    private static Rectangle FindContent(Bitmap bitmap)
    {
        int minX = bitmap.Width;
        int minY = bitmap.Height;
        int maxX = -1;
        int maxY = -1;
        for (int y = 0; y < bitmap.Height; y++)
        {
            for (int x = 0; x < bitmap.Width; x++)
            {
                if (bitmap.GetPixel(x, y).A <= 8)
                    continue;
                if (x < minX) minX = x;
                if (y < minY) minY = y;
                if (x > maxX) maxX = x;
                if (y > maxY) maxY = y;
            }
        }
        if (maxX < minX || maxY < minY)
            return Rectangle.Empty;
        return Rectangle.FromLTRB(minX, minY, maxX + 1, maxY + 1);
    }

    private static void WriteIco(Bitmap master, string iconPath)
    {
        int[] sizes = new int[] { 16, 20, 24, 32, 40, 48, 64, 128, 256 };
        List<byte[]> frames = new List<byte[]>();
        for (int i = 0; i < sizes.Length; i++)
        {
            using (Bitmap frame = new Bitmap(sizes[i], sizes[i], PixelFormat.Format32bppArgb))
            using (Graphics graphics = Graphics.FromImage(frame))
            using (MemoryStream stream = new MemoryStream())
            {
                graphics.Clear(Color.Transparent);
                graphics.CompositingMode = CompositingMode.SourceOver;
                graphics.CompositingQuality = CompositingQuality.HighQuality;
                graphics.InterpolationMode = InterpolationMode.HighQualityBicubic;
                graphics.SmoothingMode = SmoothingMode.HighQuality;
                graphics.PixelOffsetMode = PixelOffsetMode.HighQuality;
                graphics.DrawImage(master, new Rectangle(0, 0, sizes[i], sizes[i]));
                frame.Save(stream, ImageFormat.Png);
                frames.Add(stream.ToArray());
            }
        }

        using (FileStream file = new FileStream(iconPath, FileMode.Create, FileAccess.Write))
        using (BinaryWriter writer = new BinaryWriter(file))
        {
            writer.Write((ushort)0);
            writer.Write((ushort)1);
            writer.Write((ushort)frames.Count);
            int offset = 6 + frames.Count * 16;
            for (int i = 0; i < frames.Count; i++)
            {
                int size = sizes[i];
                writer.Write((byte)(size >= 256 ? 0 : size));
                writer.Write((byte)(size >= 256 ? 0 : size));
                writer.Write((byte)0);
                writer.Write((byte)0);
                writer.Write((ushort)1);
                writer.Write((ushort)32);
                writer.Write((uint)frames[i].Length);
                writer.Write((uint)offset);
                offset += frames[i].Length;
            }
            for (int i = 0; i < frames.Count; i++)
                writer.Write(frames[i]);
        }
    }
}
'@

Add-Type -TypeDefinition $source -Language CSharp -ReferencedAssemblies @("System.Drawing.dll")
[DigitalHumanIconBuilder]::Build($sourcePath, $iconPath, $previewPath)

Write-Host "Icon:    $iconPath"
Write-Host "Preview: $previewPath"
