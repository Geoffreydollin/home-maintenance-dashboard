/* =========================================================================
   Daily tip — one short home-care line per day for the Home overview.
   Picked by day of the year, so it's the same all day and works offline.
   To add one, just append to the list.
   ========================================================================= */
const DAILY_TIPS = [
  "Hold the AC filter up to a light. If you can't see through it, change it.",
  "Do you know where the main water shutoff is? Make sure everyone else does too.",
  "Press the test button on one smoke alarm today.",
  "A cup of white vinegar down the AC drain line helps keep it clear.",
  "Look under each sink for damp spots. A slow leak is cheap to fix early.",
  "Clear the lint screen, then check the vent outside is blowing freely.",
  "Run water in any sink or shower that rarely gets used, so the trap stays full.",
  "Trip and reset a GFCI outlet to be sure it still works.",
  "Walk around the house once. You'll spot something.",
  "Keep plants about two feet clear of the outdoor AC unit.",
  "Take photos of each room. They make any insurance claim much easier.",
  "Check the pressure gauge on the fire extinguisher. It should sit in the green.",
  "A squeaky hinge usually needs only a drop of lubricant on the pin.",
  "Vacuum the refrigerator coils. It runs better when they're clean.",
  "Look at the washing machine hoses. Bulges or cracks mean replace them.",
  "Tighten one loose handle, knob or towel bar today.",
  "Clean the range hood filter. Hot soapy water does most of the work.",
  "After heavy rain, check that water is draining away from the house.",
  "Write the breaker labels again if you can't read them in dim light.",
  "Run the bathroom fan for twenty minutes after a shower to keep mildew away.",
  "Descale the shower head by soaking it in vinegar.",
  "Check the caulk around the tub. Gaps let water in behind the wall.",
  "Clean the dishwasher filter. Many people don't know theirs has one.",
  "Look up at the ceilings. A new stain means a new leak.",
  "Put a flashlight somewhere you could find it in the dark.",
  "Check that windows and doors close snugly. Weatherstripping is an easy fix.",
  "Rinse the window tracks so rain can drain out of them.",
  "Glance at the water meter with everything off. If it's moving, find out why.",
  "Wipe the dust off the ceiling fan blades before turning it up.",
  "Note the date you change something. Future you will be glad.",
  "Test the garage door's auto-reverse with a piece of wood on the floor.",
];
function dailyTip(date) {
  const day = Math.floor((Date.UTC(date.getFullYear(), date.getMonth(), date.getDate())
    - Date.UTC(date.getFullYear(), 0, 1)) / 86400000);
  return DAILY_TIPS[day % DAILY_TIPS.length];
}
