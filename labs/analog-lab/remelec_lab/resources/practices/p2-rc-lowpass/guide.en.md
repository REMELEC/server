# P2 · RC low-pass filter

You will measure the frequency response of an RC filter with R = 1 kΩ and C = 100 nF.

## Build

1. Load the **starting circuit**: the generator (**AFG**) drives R1; capacitor C1 goes from the output to **GND**.
2. **CH1** measures the input and **CH2** the output.

## Measure

1. Compute the cut-off frequency f_c = 1/(2πRC).
2. With a 2 Vpp sine, measure input and output Vpp and the phase shift at 100 Hz, f_c and 10·f_c.
3. Check that at f_c the output is 1/√2 of the input and the phase −45°.

## Think

- This circuit has no diode: it is a low-pass filter, not a rectifier.
  A sinusoidal input produces an attenuated, delayed sine wave; an input
  offset shifts both signals.
- Try a 1 kHz square wave and watch the capacitor charge and discharge toward
  each input level. Use the same vertical scale for CH1 and CH2 to compare
  their amplitudes.
- In a rectifier with a filter, the diode lets the capacitor charge near the
  peaks and prevents it from discharging back into the source. Between peaks
  the capacitor supplies the load and its voltage falls.
