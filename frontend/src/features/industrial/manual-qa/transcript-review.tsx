import { useState } from "react";

export function words(text: string) {
  return text.normalize("NFC").toLocaleLowerCase("tr").match(/[\p{L}\p{N}-]+/gu) ?? [];
}

export function distance(reference: string[], hypothesis: string[]) {
  let costs = Array.from({ length: hypothesis.length + 1 }, (_, index) => index);
  reference.forEach((expected, index) => {
    const next = [index + 1];
    hypothesis.forEach((actual, j) => {
      next.push(Math.min(costs[j + 1] + 1, next[j] + 1, costs[j] + Number(actual !== expected)));
    });
    costs = next;
  });
  return costs[hypothesis.length];
}

export function TranscriptReview({ transcript, normalized }: { transcript?: string; normalized?: string }) {
  const [reference, setReference] = useState("");
  const actual = words(transcript ?? "");
  const expected = words(reference);
  const observedChars = Array.from(actual.join(" "));
  const expectedChars = Array.from(expected.join(" "));
  const percentage = (errors: number, total: number) =>
    (errors / total).toLocaleString("tr-TR", { style: "percent", maximumFractionDigits: 2 });

  return (
    <>
      <h2>Transkript doğruluğu</h2>
      {transcript ? <>
        <p>{transcript}</p>
        <label>Karşılaştırmak için söylediğiniz metin
          <textarea rows={3} maxLength={3000} value={reference} onChange={event => setReference(event.target.value)} />
        </label>
        {expected.length > 0
          ? <>
            <p>Ham WER · {percentage(distance(expected, actual), expected.length)}{" · "}
              Ham CER · {percentage(distance(expectedChars, observedChars), expectedChars.length)}</p>
            {normalized !== undefined && <p>Normalize WER · {percentage(distance(expected, words(normalized)), expected.length)}
              {" · "}Normalize CER · {percentage(distance(expectedChars, Array.from(words(normalized).join(" "))), expectedChars.length)}</p>}
          </>
          : <small>Referans metni eklediğinizde sözcük ve karakter hata oranları tarayıcıda hesaplanır.</small>}
      </> : <p>Henüz bir transkript alınmadı.</p>}
    </>
  );
}
