// Only applied when saving a new draft. The saved text is the exact input to
// generation and stays editable until the first job starts.
export const positiveGuide = [
  "One character, full body, orthographic front view. Centre the figure on a plain light grey background with clear space above the head, beside both hands and below both soles.",
  "Natural human proportions, head in scale with the shoulders, level eyes, clear facial features, neutral expression and gaze straight ahead.",
  "Relaxed symmetrical A-pose, arms angled slightly away from the torso with visible gaps. Both hands empty, wrists straight, four relaxed fingers and one thumb on each hand. Keep hands clear of the hips. Feet planted apart and pointed forwards.",
  "Even studio lighting, readable garment seams, crisp silhouette and consistent anatomy for 3D reconstruction.",
].join(" ");
export const negativeGuide = [
  "multiple characters, turnaround sheet, cropped head, cropped hands, missing feet, perspective distortion",
  "oversized head, tiny head, elongated neck, unequal limbs, twisted wrists, arms fused to torso, joined legs",
  "extra fingers, fused fingers, missing fingers, clenched fists, crossed eyes, blurred face, duplicate features, text, watermark",
].join(", ");

export function guidedPrompts(positive:string,negative:string) {
  const append=(text:string,guide:string)=>{
    if (text.includes(guide)) return text;
    return [text.trim(),guide].filter(Boolean).join("\n\n");
  };
  if (!positive.trim()) throw Error("Describe the character before saving the draft.");
  const positive_prompt=append(positive,positiveGuide);
  const negative_prompt=append(negative,negativeGuide);
  if (Math.max(positive_prompt.length,negative_prompt.length)>16000) {
    throw Error("Shorten the description or turn off anatomy guidance to fit the prompt limit.");
  }
  return {positive_prompt,negative_prompt};
}
