/**
 * What the deployed agent runs, where that differs from the recorded
 * evaluation. Written by hand on purpose: evalSnapshot.ts describes the run,
 * and the run didn't use this model. Keep it equal to SYNTHESIS_MODEL on the
 * deployed agent (Deploy.md §2).
 */
export const deployedSynthesis = 'gpt-6-luna';
