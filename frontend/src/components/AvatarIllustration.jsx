const HAIR_BACK_LONG =
  "M50 14 C30 14 20 30 20 48 C20 64 22 78 26 92 L34 92 C31 76 30 62 32 50 " +
  "C33 60 33 74 34 92 L66 92 C67 74 67 60 68 50 C70 62 69 76 66 92 L74 92 " +
  "C78 78 80 64 80 48 C80 30 70 14 50 14 Z";

const HAIR_TOP =
  "M29 40 A21 21 0 0 1 71 40 L71 28 A21 23 0 0 0 29 28 Z";

const HAIR_SHORT_CAP =
  "M28 38 A22 22 0 0 1 72 38 L71 30 Q60 22 50 22 Q40 22 29 30 Z";

const STUBBLE =
  "M32 52 A21 21 0 0 0 68 52 L68 58 A21 15 0 0 1 32 58 Z";

/**
 * Parametric illustrated avatar (flat "cartoon" style) -- fills the
 * existing .employee-card-avatar square in place of PersonIcon for
 * employees that have a preset in EMPLOYEE_AVATAR_PRESETS.
 */
export default function AvatarIllustration({ hairStyle, hairColor, skinTone, clothesColor, bgColor, stubble }) {
  return (
    <svg className="employee-card-avatar-illustration" viewBox="0 0 100 100" width="100%" height="100%">
      <rect x="0" y="0" width="100" height="100" fill={bgColor} />
      {hairStyle === "long" && <path d={HAIR_BACK_LONG} fill={hairColor} />}
      <ellipse cx="50" cy="112" rx="34" ry="26" fill={clothesColor} />
      <rect x="43" y="60" width="14" height="16" rx="4" fill={skinTone} />
      <circle cx="50" cy="42" r="21" fill={skinTone} />
      {stubble && <path d={STUBBLE} fill="#2b2b2b" opacity="0.12" />}
      <path d={hairStyle === "long" ? HAIR_TOP : HAIR_SHORT_CAP} fill={hairColor} />
      <path d="M39 37 Q43 34 47 37" stroke="#3a2818" strokeWidth="2" fill="none" strokeLinecap="round" />
      <path d="M53 37 Q57 34 61 37" stroke="#3a2818" strokeWidth="2" fill="none" strokeLinecap="round" />
      <ellipse cx="43" cy="43" rx="2.6" ry="3.2" fill="#2b2b2b" />
      <ellipse cx="57" cy="43" rx="2.6" ry="3.2" fill="#2b2b2b" />
      {hairStyle === "long" && (
        <>
          <ellipse cx="35" cy="50" rx="4" ry="2.4" fill="#ff9d9d" opacity="0.35" />
          <ellipse cx="65" cy="50" rx="4" ry="2.4" fill="#ff9d9d" opacity="0.35" />
        </>
      )}
      <path d="M42 52 Q50 58 58 52" stroke="#8a4a3a" strokeWidth="2.5" fill="none" strokeLinecap="round" />
    </svg>
  );
}

export const EMPLOYEE_AVATAR_PRESETS = {
  101: { hairStyle: "short", hairColor: "#caa15a", skinTone: "#f2c9a1", clothesColor: "#ff7043", bgColor: "#fff3d6" },
  103: { hairStyle: "long", hairColor: "#4a3324", skinTone: "#e8b48a", clothesColor: "#7c5cff", bgColor: "#dfe7fd" },
  104: { hairStyle: "long", hairColor: "#8a4a1e", skinTone: "#c78a52", clothesColor: "#ff8a65", bgColor: "#ffe3d6" },
  105: { hairStyle: "short", hairColor: "#2b2321", skinTone: "#e8b48a", clothesColor: "#3aa1c9", bgColor: "#dff5e1", stubble: true },
};
