// Keep the seller's declaration readable in legacy clients and frozen order descriptions.
export const disclosureLabels = {
  unspecified: "卖家未说明",
  none: "卖家确认无已知瑕疵",
  known: "有已知瑕疵",
} as const;
export type Disclosure = keyof typeof disclosureLabels;
const choices: Disclosure[] = ["unspecified", "none", "known"];
const prefix = (choice: Disclosure) =>
  "【瑕疵声明：" + disclosureLabels[choice] + "】";

export function readDisclosure(text: string) {
  for (const disclosure of choices) {
    const marker = prefix(disclosure);
    if (text.startsWith(marker)) {
      return {
        disclosure,
        description: text.slice(marker.length).replace(/^ /, ""),
      };
    }
  }
  return { disclosure: "unspecified" as const, description: text };
}

export function packDisclosure(disclosure: Disclosure, description: string) {
  if (
    disclosure === "unspecified" &&
    !choices.some((choice) => description.startsWith(prefix(choice)))
  ) {
    return description;
  }
  return [prefix(disclosure), description].filter(Boolean).join(" ");
}
