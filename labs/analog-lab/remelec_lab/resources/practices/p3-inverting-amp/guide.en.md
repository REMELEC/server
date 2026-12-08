# P3 · Inverting amplifier

You will check that the gain of an inverting amplifier is −R2/R1.

## Build

1. Load the **starting circuit**: a TL071 (U1) with R1 = 1 kΩ at the input and R2 = 10 kΩ feedback.
2. Supply U1: pin 7 to **+12 V** and pin 4 to **−12 V**. Those pins can only supply op amps.
3. The non-inverting input (pin 3) goes to **GND**.

## Measure

1. With a 0.5 Vpp 1 kHz sine, measure Vpp on CH1 (input) and CH2 (output). Is the gain −10?
2. Raise the amplitude until the output saturates in the simulator. At which voltage?
