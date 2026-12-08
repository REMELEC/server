# P2 · Filtro RC paso bajo

Medirás la respuesta en frecuencia de un filtro RC con R = 1 kΩ y C = 100 nF.

## Montaje

1. Carga el **circuito de partida**: el generador (**AFG**) entra por R1; el condensador C1 va de la salida a **GND**.
2. **CH1** mide la entrada y **CH2** la salida.

## Medidas

1. Calcula la frecuencia de corte f_c = 1/(2πRC).
2. Con un seno de 2 Vpp, mide Vpp de entrada y salida y el desfase a 100 Hz, f_c y 10·f_c.
3. Comprueba que en f_c la salida es 1/√2 de la entrada y el desfase −45°.

## Para pensar

- Este circuito no tiene diodo: es un filtro paso bajo, no un rectificador.
  Con una señal senoidal la salida también es senoidal, pero atenuada y
  retrasada; un offset de entrada desplaza ambas señales.
- Prueba una onda cuadrada de 1 kHz y observa cómo el condensador se carga y
  descarga hacia cada nivel de entrada. La escala vertical de CH1 y CH2 debe
  ser igual para comparar sus amplitudes.
- En un rectificador con filtro, el diodo deja cargar el condensador cerca de
  los picos y evita que se descargue hacia la fuente. Entre picos el
  condensador alimenta la carga y su tensión cae.
