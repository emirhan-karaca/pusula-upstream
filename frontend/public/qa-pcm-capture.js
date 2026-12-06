/* Local QA microphone samples. The node outputs silence. */
class QAPcmCapture extends AudioWorkletProcessor {
  process(inputs) {
    const mono = inputs[0]?.[0];
    if (mono) this.port.postMessage(mono);
    return true;
  }
}

registerProcessor("qa-pcm-capture", QAPcmCapture);
