export type Draft = { title: string; description: string };
export type Ticket = { draftId: string; version: number };
// Pure acceptance rule shared by the form and race-condition tests.
export function acceptDraft(
  current: Ticket,
  incoming: Ticket,
  submitted: boolean,
) {
  return (
    !submitted &&
    current.draftId === incoming.draftId &&
    current.version === incoming.version
  );
}
export function mergeDraft(
  current: Draft,
  generated: Draft,
  dirty: { title: boolean; description: boolean },
): Draft {
  return {
    title: dirty.title ? current.title : generated.title,
    description: dirty.description
      ? current.description
      : generated.description,
  };
}
