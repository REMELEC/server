# Laboratorio de Electrónica Analógica

Una protoboard, los componentes y cuatro instrumentos: fuente de alimentación, generador de funciones, multímetro y osciloscopio. Monta el circuito que quieras, compruébalo y mídelo.

Si quieres seguir una práctica guiada, elígela en el selector de arriba: verás su guion y un botón para cargar su circuito de partida.

## Cómo se trabaja

1. **Coloca componentes.** En la pestaña **Componentes**, pulsa uno y luego un agujero de la protoboard. **R** lo gira, **Supr** lo borra; puedes arrastrarlo para moverlo.
2. **Cablea.** Pulsa un agujero o un pin de la regleta inferior y luego otro. La regleta tiene masa (**GND**), la fuente (**PSU +**), ±12 V solo para alimentar amplificadores operacionales (**+12 V**, **−12 V**), el generador (**AFG**), los canales del osciloscopio y el voltímetro (**CH1**, **CH2**) y el amperímetro (**A+**, **A−**).
3. **Comprueba.** El circuito se revisa mientras lo editas. Los errores (✕) impiden aplicarlo; los avisos (⚠) no, pero léelos.
4. **Aplica.** Solo lo aplicado se mide. Lo que cambies después queda como borrador (línea discontinua) hasta que vuelvas a aplicar.
5. **Mide** con los instrumentos de la derecha.

## Simulador y placa real

En el **simulador**, todos los componentes de la biblioteca están disponibles y los valores se calculan con ngspice, con la resolución y el ruido de los instrumentos reales.

En la **placa real**, los componentes son los que están montados en la estación que te ha tocado y las medidas son reales. Si el circuito no se puede montar en esa estación, la comprobación te dirá por qué.

Con el botón de la cabecera pasas de un modo al otro: tu circuito se conserva en este navegador. Prepara el montaje en el simulador y llévalo después a la placa.

## Límites

- Fuente: 0–12 V, límite de corriente 1–150 mA.
- Generador: hasta 100 kHz, 10 Vpp y ±5 V de offset.
- Osciloscopio y voltímetro: ±12,5 V en escala alta, ±1,25 V en escala baja.
