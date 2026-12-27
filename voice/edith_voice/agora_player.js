// Single-use, headless publisher. No microphone, remote audio or local speaker.
(() => {
  AgoraRTC.setLogLevel(4);
  AgoraRTC.disableLogUpload();
  const client = AgoraRTC.createClient({ mode: "rtc", codec: "vp8" });
  const context = new AudioContext();
  const destination = context.createMediaStreamDestination();
  destination.channelCount = 1;
  const input = destination.stream.getAudioTracks()[0];
  const track = AgoraRTC.createCustomAudioTrack({
    mediaStreamTrack: input, encoderConfig: "speech_standard"
  });
  let joined = false;
  let source;
  window.edith = {
    async open({ appId, channel, uid, token, bot }) {
      client.on("stream-message", (sender, bytes) => {
        if (Number(sender) === bot && bytes.byteLength <= 65536) {
          const view = new Uint8Array(bytes);
          let binary = "";
          for (let i = 0; i < view.length; i += 4096) {
            binary += String.fromCharCode(...view.subarray(i, i + 4096));
          }
          window.receiveCaption(btoa(binary));
        }
      });
      await context.resume();
      await client.join(appId, channel, token, uid);
      joined = true;
      // Publish silence while the agent starts, so it can subscribe before word one.
      await client.publish(track);
    },
    async play(encoded) {
      const bytes = atob(encoded);
      const audio = context.createBuffer(1, bytes.length / 2, 16000);
      const samples = audio.getChannelData(0);
      for (let i = 0; i < samples.length; i++) {
        const pcm = bytes.charCodeAt(i * 2) | (bytes.charCodeAt(i * 2 + 1) << 8);
        samples[i] = ((pcm << 16) >> 16) / 32768;
      }
      source = context.createBufferSource();
      source.buffer = audio;
      source.connect(destination);
      await context.resume();
      await new Promise((resolve) => {
        source.addEventListener("ended", resolve, { once: true });
        source.start(context.currentTime + 0.3);
      });
      return samples.length;
    },
    async close() {
      if (source) source.disconnect();
      track.close();
      input.stop();
      await context.close();
      if (joined) await client.leave();
    }
  };
})();
