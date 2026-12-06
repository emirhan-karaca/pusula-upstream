const SAMPLE_RATE = 16000;

function waveFile(packets: Float32Array[], rate: number, maxSeconds: number) {
  const frames = Math.min(rate * maxSeconds, packets.reduce((count, packet) => count + packet.length, 0));
  if (!frames) throw new Error("Mikrofondan örnek alınamadı.");
  const buffer = new ArrayBuffer(44 + 2 * frames);
  const writer = new DataView(buffer);
  const tag = (offset: number, value: string) => {
    for (let index = 0; index < value.length; index++) writer.setUint8(offset + index, value.charCodeAt(index));
  };
  tag(0, "RIFF");
  writer.setUint32(4, buffer.byteLength - 8, true);
  tag(8, "WAVE");
  tag(12, "fmt ");
  writer.setUint32(16, 16, true);
  writer.setUint16(20, 1, true);
  writer.setUint16(22, 1, true);
  writer.setUint32(24, rate, true);
  writer.setUint32(28, 2 * rate, true);
  writer.setUint16(32, 2, true);
  writer.setUint16(34, 16, true);
  tag(36, "data");
  writer.setUint32(40, frames * 2, true);
  let frame = 0;
  for (const packet of packets) {
    for (const sample of packet) {
      if (frame === frames) break;
      const bounded = Math.max(-1, Math.min(1, sample));
      writer.setInt16(44 + 2 * frame++, bounded < 0 ? bounded * 32768 : bounded * 32767, true);
    }
  }
  return new File([buffer], "mikrofon.wav", { type: "audio/wav" });
}

export async function startMicrophone(
  maxSeconds: number,
  elapsed: (seconds: number) => void,
  done: (result: File | Error) => void,
  signal: AbortSignal,
) {
  if (!navigator.mediaDevices?.getUserMedia) throw new Error("Bu yerel tarayıcıda mikrofon kullanılamıyor.");
  const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1 } });
  let context: AudioContext | undefined;
  try {
    signal.throwIfAborted();
    context = new AudioContext({ sampleRate: SAMPLE_RATE });
    await context.audioWorklet.addModule("/qa-pcm-capture.js");
    const mic = context.createMediaStreamSource(stream);
    const capture = new AudioWorkletNode(context, "qa-pcm-capture");
    const silent = context.createGain();
    const packets: Float32Array[] = [];
    const rate = context.sampleRate;
    silent.gain.value = 0;
    let frames = 0;
    capture.port.onmessage = (event: MessageEvent<Float32Array>) => {
      if (frames >= rate * maxSeconds) return;
      frames += event.data.length;
      packets.push(event.data);
    };
    mic.connect(capture).connect(silent).connect(context.destination);
    await context.resume();
    signal.throwIfAborted();
    const started = performance.now();
    let closed = false;
    const abort = (): void => { stop(false); };
    const stop = (keep = true) => {
      if (closed) return;
      closed = true;
      window.clearTimeout(timer);
      window.clearInterval(ticker);
      signal.removeEventListener("abort", abort);
      stream.getTracks().forEach(track => track.stop());
      capture.port.close();
      void context?.close();
      if (!keep) return;
      try {
        done(waveFile(packets, rate, maxSeconds));
      } catch (error) {
        done(error instanceof Error ? error : new Error("Ses kaydı hazırlanamadı."));
      }
    };
    const ticker = window.setInterval(() => {
      elapsed(Math.min(maxSeconds, Math.floor((performance.now() - started) / 1000)));
    }, 200);
    const timer = window.setTimeout(stop, maxSeconds * 1000);
    signal.addEventListener("abort", abort, { once: true });
    return stop;
  } catch (error) {
    stream.getTracks().forEach(track => track.stop());
    if (context) void context.close();
    throw error;
  }
}
