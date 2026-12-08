# Analog Electronics Lab

A breadboard, the components and four instruments: power supply, function generator, multimeter and oscilloscope. Build any circuit you like, check it and measure it.

To follow a guided practice, pick it in the selector above: you get its worksheet and a button to load its starting circuit.

## How it works

1. **Place parts.** In the **Parts** tab, click one and then a hole of the breadboard. **R** rotates it, **Del** deletes it; drag it to move it.
2. **Wire.** Click a hole or a pin of the header below, then another. The header has ground (**GND**), the supply (**PSU +**), ±12 V only to power op amps (**+12 V**, **−12 V**), the generator (**AFG**), the oscilloscope and voltmeter channels (**CH1**, **CH2**) and the ammeter (**A+**, **A−**).
3. **Check.** The circuit is checked while you edit. Errors (✕) prevent applying it; warnings (⚠) do not, but read them.
4. **Apply.** Only what is applied is measured. Later changes stay as a draft (dashed) until you apply again.
5. **Measure** with the instruments on the right.

## Simulator and real station

In the **simulator** every part of the library is available and the values are computed with ngspice, with the resolution and noise of the real instruments.

On the **real station** the parts are those fitted on the station you were given and the measurements are real. If the circuit cannot be built on that station, the check tells you why.

The button in the header takes you to the other mode: your circuit is kept in this browser. Prepare it in the simulator, then take it to the station.

## Limits

- Supply: 0–12 V, current limit 1–150 mA.
- Generator: up to 100 kHz, 10 Vpp and ±5 V offset.
- Oscilloscope and voltmeter: ±12.5 V on the high range, ±1.25 V on the low range.
