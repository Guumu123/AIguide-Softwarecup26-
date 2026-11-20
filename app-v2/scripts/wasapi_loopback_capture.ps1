param(
    [Parameter(Mandatory = $true)][string]$Audio,
    [Parameter(Mandatory = $true)][string]$Metadata,
    [Parameter(Mandatory = $true)][string]$StopFile,
    [double]$MaxSeconds = 600
)

$ErrorActionPreference = "Stop"

$source = @'
using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

namespace GuidePwa
{
    [ComImport]
    [Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")]
    internal class MMDeviceEnumeratorComObject
    {
    }

    [ComImport]
    [Guid("A95664D2-9614-4F35-A746-DE8DB63617E6")]
    [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface IMMDeviceEnumerator
    {
        [PreserveSig]
        int EnumAudioEndpoints(int dataFlow, int stateMask, out IntPtr devices);

        [PreserveSig]
        int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice device);

        [PreserveSig]
        int GetDevice(
            [MarshalAs(UnmanagedType.LPWStr)] string id,
            out IMMDevice device);
    }

    [ComImport]
    [Guid("D666063F-1587-4E43-81F1-B948E807363F")]
    [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface IMMDevice
    {
        [PreserveSig]
        int Activate(
            ref Guid iid,
            uint clsCtx,
            IntPtr activationParams,
            [MarshalAs(UnmanagedType.IUnknown)] out object interfacePtr);

        [PreserveSig]
        int OpenPropertyStore(uint access, out IntPtr properties);

        [PreserveSig]
        int GetId([MarshalAs(UnmanagedType.LPWStr)] out string id);

        [PreserveSig]
        int GetState(out uint state);
    }

    [ComImport]
    [Guid("1CB9AD4C-DBFA-4c32-B178-C2F568A703B2")]
    [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface IAudioClient
    {
        [PreserveSig]
        int Initialize(
            int shareMode,
            uint streamFlags,
            long bufferDuration,
            long periodicity,
            IntPtr format,
            IntPtr sessionGuid);

        [PreserveSig]
        int GetBufferSize(out uint frames);

        [PreserveSig]
        int GetStreamLatency(out long latency);

        [PreserveSig]
        int GetCurrentPadding(out uint frames);

        [PreserveSig]
        int IsFormatSupported(int shareMode, IntPtr format, out IntPtr closest);

        [PreserveSig]
        int GetMixFormat(out IntPtr format);

        [PreserveSig]
        int GetDevicePeriod(out long defaultPeriod, out long minPeriod);

        [PreserveSig]
        int Start();

        [PreserveSig]
        int Stop();

        [PreserveSig]
        int Reset();

        [PreserveSig]
        int SetEventHandle(IntPtr eventHandle);

        [PreserveSig]
        int GetService(
            ref Guid iid,
            [MarshalAs(UnmanagedType.IUnknown)] out object service);
    }

    [ComImport]
    [Guid("C8ADBD64-E71E-48a0-A4DE-185C395CD317")]
    [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface IAudioCaptureClient
    {
        [PreserveSig]
        int GetBuffer(
            out IntPtr data,
            out int frames,
            out uint flags,
            out long devicePosition,
            out long qpcPosition);

        [PreserveSig]
        int ReleaseBuffer(int frames);

        [PreserveSig]
        int GetNextPacketSize(out int frames);
    }

    [StructLayout(LayoutKind.Sequential, Pack = 2)]
    internal struct WAVEFORMATEX
    {
        public ushort wFormatTag;
        public ushort nChannels;
        public uint nSamplesPerSec;
        public uint nAvgBytesPerSec;
        public ushort nBlockAlign;
        public ushort wBitsPerSample;
        public ushort cbSize;
    }

    public static class WasapiLoopbackCapture
    {
        private const int ERender = 0;
        private const int EConsole = 0;
        private const uint ClsCtxAll = 0x17;
        private const int ShareModeShared = 0;
        private const uint StreamFlagsLoopback = 0x00020000;
        private const uint BufferFlagsSilent = 0x00000002;
        private const int RpcChangedMode = unchecked((int)0x80010106);

        [DllImport("ole32.dll")]
        private static extern int CoInitializeEx(IntPtr reserved, uint coInit);

        [DllImport("ole32.dll")]
        private static extern void CoUninitialize();

        [DllImport("ole32.dll")]
        private static extern int CoCreateInstance(
            ref Guid clsid,
            IntPtr outer,
            uint clsCtx,
            ref Guid iid,
            [MarshalAs(UnmanagedType.IUnknown)] out object instance);

        private static void Check(int hr)
        {
            if (hr < 0)
            {
                Marshal.ThrowExceptionForHR(hr);
            }
        }

        private static byte[] ConvertInt16(
            byte[] raw,
            int frames,
            WAVEFORMATEX format)
        {
            int channels = format.nChannels;
            int frameCount = frames * channels;
            int bytesPerSample = format.wBitsPerSample / 8;
            bool isFloat = format.wFormatTag == 3;
            byte[] converted = new byte[frames * channels * 2];
            for (int i = 0; i < frameCount; i++)
            {
                short value;
                int offset = i * bytesPerSample;
                if (isFloat && bytesPerSample == 4)
                {
                    float sample = BitConverter.ToSingle(raw, offset);
                    sample = Math.Max(-1.0f, Math.Min(1.0f, sample));
                    value = (short)Math.Round(sample * 32767.0f);
                }
                else if (bytesPerSample == 2)
                {
                    value = BitConverter.ToInt16(raw, offset);
                }
                else if (bytesPerSample == 4)
                {
                    int sample = BitConverter.ToInt32(raw, offset);
                    value = (short)(sample >> 16);
                }
                else
                {
                    throw new NotSupportedException(
                        "Unsupported mix format: " + format.wBitsPerSample + " bits");
                }
                converted[i * 2] = (byte)(value & 0xff);
                converted[i * 2 + 1] = (byte)((value >> 8) & 0xff);
            }
            return converted;
        }

        private static void WriteWave(
            string path,
            MemoryStream pcm,
            int sampleRate,
            int channels)
        {
            using (FileStream file = File.Create(path))
            using (BinaryWriter writer = new BinaryWriter(file))
            {
                int dataSize = (int)pcm.Length;
                writer.Write(new char[] { 'R', 'I', 'F', 'F' });
                writer.Write(36 + dataSize);
                writer.Write(new char[] { 'W', 'A', 'V', 'E' });
                writer.Write(new char[] { 'f', 'm', 't', ' ' });
                writer.Write(16);
                writer.Write((short)1);
                writer.Write((short)channels);
                writer.Write(sampleRate);
                writer.Write(sampleRate * channels * 2);
                writer.Write((short)(channels * 2));
                writer.Write((short)16);
                writer.Write(new char[] { 'd', 'a', 't', 'a' });
                writer.Write(dataSize);
                pcm.Position = 0;
                pcm.CopyTo(file);
            }
        }

        public static void Capture(
            string audioPath,
            string metadataPath,
            string stopFilePath,
            double maxSeconds)
        {
            int hr = CoInitializeEx(IntPtr.Zero, 0);
            bool initialized = hr == 0 || hr == 1;
            if (!initialized && hr != RpcChangedMode)
            {
                Check(hr);
            }
            try
            {
                Guid enumeratorClsid =
                    new Guid("BCDE0395-E52F-467C-8E3D-C4579291692E");
                Guid enumeratorIid =
                    new Guid("A95664D2-9614-4F35-A746-DE8DB63617E6");
                object enumeratorObject;
                Check(CoCreateInstance(
                    ref enumeratorClsid,
                    IntPtr.Zero,
                    ClsCtxAll,
                    ref enumeratorIid,
                    out enumeratorObject));
                IMMDeviceEnumerator enumerator =
                    (IMMDeviceEnumerator)enumeratorObject;
                IMMDevice device;
                Check(enumerator.GetDefaultAudioEndpoint(ERender, EConsole, out device));

                Guid audioClientIid =
                    new Guid("1CB9AD4C-DBFA-4c32-B178-C2F568A703B2");
                object audioClientObject;
                Check(device.Activate(
                    ref audioClientIid,
                    ClsCtxAll,
                    IntPtr.Zero,
                    out audioClientObject));
                IAudioClient audioClient = (IAudioClient)audioClientObject;

                IntPtr formatPointer;
                Check(audioClient.GetMixFormat(out formatPointer));
                WAVEFORMATEX format =
                    (WAVEFORMATEX)Marshal.PtrToStructure(
                        formatPointer,
                        typeof(WAVEFORMATEX));
                if (format.wFormatTag == 0xfffe && format.wBitsPerSample == 32)
                {
                    format.wFormatTag = 3;
                }

                Check(audioClient.Initialize(
                    ShareModeShared,
                    StreamFlagsLoopback,
                    10000000,
                    0,
                    formatPointer,
                    IntPtr.Zero));

                Guid captureClientIid =
                    new Guid("C8ADBD64-E71E-48a0-A4DE-185C395CD317");
                object captureClientObject;
                Check(audioClient.GetService(
                    ref captureClientIid,
                    out captureClientObject));
                IAudioCaptureClient captureClient =
                    (IAudioCaptureClient)captureClientObject;

                MemoryStream pcm = new MemoryStream();
                MemoryStream packetPcm = new MemoryStream();
                List<long> packetArrivals = new List<long>();
                List<int> packetOffsets = new List<int>();
                List<int> packetLengths = new List<int>();
                DateTime started = DateTime.UtcNow;
                long startedAtMs = (long)(
                    started.Subtract(new DateTime(1970, 1, 1)).TotalMilliseconds);
                Check(audioClient.Start());
                try
                {
                    while (
                        !File.Exists(stopFilePath)
                        && (DateTime.UtcNow - started).TotalSeconds < maxSeconds)
                    {
                        int packetFrames;
                        Check(captureClient.GetNextPacketSize(out packetFrames));
                        while (packetFrames > 0)
                        {
                            IntPtr data;
                            int frames;
                            uint flags;
                            long devicePosition;
                            long qpcPosition;
                            Check(captureClient.GetBuffer(
                                out data,
                                out frames,
                                out flags,
                                out devicePosition,
                                out qpcPosition));
                            if (frames > 0)
                            {
                                if ((flags & BufferFlagsSilent) != 0)
                                {
                                    byte[] silence =
                                        new byte[frames * format.nChannels * 2];
                                    pcm.Write(silence, 0, silence.Length);
                                }
                                else
                                {
                                    long arrivalMs = (long)(
                                        DateTime.UtcNow.Subtract(
                                            new DateTime(1970, 1, 1)).TotalMilliseconds);
                                    int byteCount = frames * format.nBlockAlign;
                                    byte[] raw = new byte[byteCount];
                                    Marshal.Copy(data, raw, 0, byteCount);
                                    byte[] converted =
                                        ConvertInt16(raw, frames, format);
                                    packetArrivals.Add(arrivalMs);
                                    packetOffsets.Add((int)packetPcm.Length);
                                    packetLengths.Add(converted.Length);
                                    packetPcm.Write(
                                        converted,
                                        0,
                                        converted.Length);
                                    pcm.Write(converted, 0, converted.Length);
                                }
                            }
                            Check(captureClient.ReleaseBuffer(frames));
                            Check(captureClient.GetNextPacketSize(out packetFrames));
                        }
                        Thread.Sleep(10);
                    }
                }
                finally
                {
                    audioClient.Stop();
                }

                Directory.CreateDirectory(Path.GetDirectoryName(audioPath));
                Directory.CreateDirectory(Path.GetDirectoryName(metadataPath));
                WriteWave(
                    audioPath,
                    pcm,
                    (int)format.nSamplesPerSec,
                    format.nChannels);
                string packetPath =
                    Path.ChangeExtension(metadataPath, ".packets.pcm");
                File.WriteAllBytes(packetPath, packetPcm.ToArray());
                long stoppedAtMs = (long)(
                    DateTime.UtcNow.Subtract(
                        new DateTime(1970, 1, 1)).TotalMilliseconds);
                string escapedAudio = audioPath.Replace("\\", "\\\\");
                string escapedPackets = packetPath.Replace("\\", "\\\\");
                StringBuilder packetJson = new StringBuilder();
                for (int i = 0; i < packetArrivals.Count; i++)
                {
                    if (i > 0)
                    {
                        packetJson.Append(",\n");
                    }
                    packetJson.AppendFormat(
                        "    {{\"arrival_ms\": {0}, \"offset\": {1}, " +
                        "\"length\": {2}}}",
                        packetArrivals[i],
                        packetOffsets[i],
                        packetLengths[i]);
                }
                double capturedSeconds =
                    pcm.Length / (double)(
                        format.nSamplesPerSec * format.nChannels * 2);
                string metadata = string.Format(
                    "{{\n" +
                    "  \"started_at_ms\": {0},\n" +
                    "  \"stopped_at_ms\": {1},\n" +
                    "  \"samplerate\": {2},\n" +
                    "  \"channels\": {3},\n" +
                    "  \"block_ms\": 10.0,\n" +
                    "  \"captured_seconds\": {4},\n" +
                    "  \"audio_file\": \"{5}\",\n" +
                    "  \"packet_file\": \"{6}\",\n" +
                    "  \"packets\": [\n{7}\n  ]\n" +
                    "}}\n",
                    startedAtMs,
                    stoppedAtMs,
                    format.nSamplesPerSec,
                    format.nChannels,
                    Math.Round(capturedSeconds, 3),
                    escapedAudio,
                    escapedPackets,
                    packetJson);
                File.WriteAllText(metadataPath, metadata);
                Console.WriteLine("CAPTURE_OK " + audioPath);
            }
            finally
            {
                if (initialized)
                {
                    CoUninitialize();
                }
            }
        }
    }
}
'@

Add-Type -TypeDefinition $source -Language CSharp
[GuidePwa.WasapiLoopbackCapture]::Capture(
    (Resolve-Path -LiteralPath (Split-Path -Parent $Audio)).Path +
        "\" + (Split-Path -Leaf $Audio),
    (Resolve-Path -LiteralPath (Split-Path -Parent $Metadata)).Path +
        "\" + (Split-Path -Leaf $Metadata),
    (Resolve-Path -LiteralPath (Split-Path -Parent $StopFile)).Path +
        "\" + (Split-Path -Leaf $StopFile),
    $MaxSeconds
)
