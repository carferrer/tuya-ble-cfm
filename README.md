# Tuya BLE CFM

Integración personalizada de Home Assistant para las cerraduras Tuya BLE de esta instalación. Este fork mantiene un catálogo reducido y el transporte BLE que se ha probado en las cerraduras reales.

Permite controlar las funciones básicas, configurar cuándo conectar por Bluetooth y recuperar registros locales de aperturas y alarmas. Los eventos incluyen la hora original de la cerradura y un identificador de tipo estable para automatizaciones y archivos externos.

## Estado actual

### Descubrimiento Bluetooth

Se descartan anuncios con estructuras Bluetooth truncadas o longitudes de UUID
imposibles antes de abrir la configuración o incluirlos en el selector manual.
Una dirección rechazada puede descubrirse de nuevo cuando llegue un anuncio
válido; no se añade a la lista de omitidos. Se limpian tanto el historial de
anuncios de esa dirección como el de coincidencias del servicio: así, un paquete
corregido puede volver a descubrirse aunque solo cambien sus bytes originales
y los datos interpretados sigan siendo iguales.

El filtro no exige un nombre, una MAC de fabricante, un modelo conocido, una
intensidad de señal mínima ni credenciales previas en Tuya. Los adaptadores que
no proporcionan el paquete original conservan el descubrimiento basado en los
datos del servicio Tuya. No se modifican las omisiones existentes, las entidades
ni el transporte de las cerraduras configuradas.

Esta validación filtra corrupción estructural verificable. No permite distinguir
una MAC alterada si todo el anuncio sigue siendo válido; bloquear por parecido
con otra MAC podría ocultar dispositivos nuevos legítimos.

### Funciones consolidadas

Consolidado en `main`:

- Corrección del acuse de recibo de registros con fecha para recuperar varios registros pendientes en una conexión.
- Eventos de apertura y de alarma independientes, con protección persistente contra duplicados.
- Atributo `event_type_id` para identificar el tipo de apertura o alarma.
- Opciones de conexión por cerradura y sincronización periódica.
- Corrección de los dominios sugeridos de `entity_id`, conservando los `unique_id` y las entidades registradas.
- Validación de frames BLE, recuperación ante fragmentos inválidos y contención de errores de longitud.

Se han probado físicamente la recuperación de varias aperturas, los accesos por huella y código, las alarmas de huella/código incorrectos y los avisos por Pushover con `event_type_id`. Los demás tipos están implementados y cubiertos por pruebas automáticas, pero todavía requieren validación física.

## DLOCK-X1: incorporación inicial

El producto `jtmspro/99gv5nmz` carga con botón «Actualizar cerradura», sensor de porcentaje de batería DP8, alarma DP21, motor DP47, cierre automático DP33, conexión y eventos de acceso/alarma. Cada unidad conserva sus identificadores e historial por dispositivo/entrada; no se fija ninguna MAC en el código. El porcentaje de batería DP8 se mantiene habilitado. No se crea Battery state (DP9) para DLOCK-X1: figura en el esquema de Tuya, pero no se ha observado en los informes BLE. Una entidad DP9 creada por una versión anterior puede permanecer en el registro de HA como ya no proporcionada y eliminarse manualmente desde sus ajustes. Los sensores de batería de las demás familias no cambian.

El transporte experimental de `99gv5nmz` usa las características FD50 `…0001…07d0` (escritura) y `…0002…07d0` (notificaciones), con tamaño de escritura negociado y petición DEVICE_INFO de dos bytes. Mantiene el marcador inicial 0x20 y adopta la versión que responda el equipo. Cada intento de conexión/autenticación tiene un límite de 45 segundos, más hasta 5 de limpieza; los fallos liberan el cliente y aplican 10 segundos de espera antes de otro intento. No reutiliza servicios GATT en caché para este modelo. El diagnóstico `fd50_connection` indica fase, tipo de error y capacidad de escritura, sin incluir claves ni contenido de tramas. La conexión FD50 se ha validado en las unidades del propietario; esto no implica compatibilidad con cualquier otro producto que anuncie FD50. La unidad real ha completado la sesión FD50 y ha emitido informes V4 durante una apertura física. Se añade lectura de 0x8006/0x8007 según el SDK de Tuya: cabecera versionada, DP con longitud de dos bytes y fechas originales en informes con hora. Solo se publican mensajes completamente válidos; se conserva el orden de DP repetidos. Se responde con el acuse de ocho bytes cuando se solicita y siempre en la misma sesión BLE. Las retransmisiones idénticas de una misma trama se confirman sin duplicar eventos. Los diagnósticos incluyen contadores e IDs de DP, nunca el contenido de las tramas. Para DLOCK-X1, `fd50_connection.v4_rejections` conserva los últimos 20 rechazos desde la carga de la entrada: motivo, posición, ID/tipo de DP y longitud declarada cuando hay cabecera completa; para fallos de cabecera indica el campo estructural no admitido. No guarda valores de DP ni bytes de las tramas. El historial no se borra al recibir un informe válido; se reinicia al recargar la entrada o reiniciar HA. La misma información estructural se registra a nivel DEBUG. Este cambio es solo diagnóstico y no relaja la validación ni cambia los acuses. La prueba física ya confirmó DP21=10 (alarma de batería baja) y DP47=false. Los rechazos identificaron DP8 (batería) y DP12 (huella) de tipo VALUE con longitud de un byte. Solo para estos dos DP de DLOCK-X1 se acepta también uint8, conservando el formato int32 estándar; no se amplían otros DP ni modelos. La prueba posterior confirmó batería 30 %, evento de huella y alarma de batería baja, con 11 informes interpretados y cero rechazos. DP47 se recibió cuatro veces como false; la app tampoco mostró un cambio de estado al abrir con huella.

Referencias de transporte: [Tuya SDK: servicios y características](https://developer.tuya.com/en/docs/iot-device-dev/Porting-Guide-BLE?id=Kam0xjtz4n6e0) y [observaciones de otra cerradura FD50](https://github.com/ShonP40/Tuya-BLE/blob/master/docs/raykube-a1-ultra-fd50.md). La secuencia de esa otra cerradura es una referencia experimental, no una validación de DLOCK-X1.

Se añaden controles exclusivos de DLOCK-X1: «Volumen (experimental)», «Abrir cerradura», «Modo paso libre» y la entidad «Cerradura» (lock, estado estimado). El volumen escribe DP31 por Bluetooth mediante V4 0x0027 y espera un informe real antes de mostrar y guardar el estado por entrada. El propietario confirmó que cambia el sonido; los tres pitidos de apertura permanecen incluso en mute. Volumen, actualización y apertura local no consultan Tuya Cloud.

La captura de una apertura válida desde la app confirmó DP71 raw de 19 bytes y respuesta de éxito. La orden llevaba miembro 1, aunque el registro posterior DP19 informó 0 en un byte. La prueba local utiliza el miembro capturado de cada unidad, no lo deduce de DP19. Se admite también uint8 en DP19 exclusivamente en el parser DLOCK, junto con DP8/12, para publicar ese evento. La app había enviado DP70 antes de la apertura capturada. El 27 de noviembre de 2026, el propietario confirmó que esta DLOCK-X1 abre desde HA con los datos privados guardados, después de reiniciar Home Assistant con su salida a Internet bloqueada y manteniendo Tuya cerrada en el iPhone. Queda validada en esta unidad la apertura local tras reiniciar HA, sin consultar Tuya Cloud ni volver a escribir DP70 desde la integración. El botón local no envía DP70, DP6, DP33 ni comandos de alta y no reintenta una apertura.

### Preparar la apertura local DLOCK-X1

1. Instalar esta rama y reiniciar HA. En Ajustes → Dispositivos y servicios → Tuya BLE, abrir «Configurar» en la entrada DLOCK-X1 y elegir «Apertura local».
2. Introducir el `seed` de esa unidad: 22 caracteres hexadecimales (identificador de cerradura de 2 bytes, verificación de 8 bytes y miembro de 1 byte). Si ya se usaba el archivo privado, copiar solo su valor `seed`, sin comillas. HA añade automáticamente el producto, ID de dispositivo y MAC de la entrada; no es necesario importarlos. Estos datos se recuperan de una apertura válida: no deben inventarse ni reutilizarse entre cerraduras.
3. Guardar. La configuración no consulta Tuya Cloud ni envía una apertura o DP70. El valor se conserva entre reinicios y actualizaciones; el campo aparece siempre vacío al volver a configurar. Dejarlo vacío conserva el valor anterior. Se guarda en la configuración privada de HA, por lo que también debe protegerse cualquier copia de seguridad.
4. Cerrar Tuya en el móvil y pulsar «Abrir cerradura» una vez con la cerradura a la vista. Se valida que el seed guardado pertenece a esa MAC, producto e ID. Si estaba desconectada, conecta y espera 1,5 segundos; después construye una fecha nueva y envía un solo DP71. El botón conserva su identificador anterior.
5. La acción espera hasta 15 segundos tras el acuse de transporte para recibir una respuesta DP71 coincidente, incluyendo fecha y verificación. Un acuse V4 no se interpreta como apertura. Un rechazo o ausencia de respuesta produce un aviso, sin reintento; comprobar el efecto físico antes de repetir. El diagnóstico `fd50_connection.dp71_local_last_result` solo contiene estado y, si existe, código de resultado; nunca la verificación.
6. Repetir después de reiniciar HA sin salida a Internet, manteniendo el acceso a la red local y al proxy. La apertura con archivo privado ya pasó esta prueba en la unidad del propietario; el propietario también confirmó la apertura con el seed en opciones y que el seed se conserva tras reiniciar HA.

La apertura utiliza exclusivamente el seed guardado en la configuración de HA. No busca, lee ni importa archivos privados. Si falta el seed o no es válido, indica cómo configurarlo y no intenta conectar ni enviar una apertura. Cada DLOCK-X1 necesita sus propios datos; no se abre automáticamente al arrancar o actualizar.

### Modo paso libre DLOCK-X1

La captura local del 27 de noviembre de 2026 confirmó la secuencia de la app: a las 23:31:31 envió DP33 Booleano false y recibió dos informes false; a las 23:31:40 envió true y recibió dos informes true. Ambas órdenes usaron V4 0x0027 y recibieron acuse de transporte correcto e informes 0x8006. El propietario confirmó físicamente que desactivar Auto-lock permite permanecer desbloqueada y activarlo vuelve a bloquear.

El interruptor «Modo paso libre» se crea habilitado por defecto para todas las DLOCK-X1 (`99gv5nmz`), incluidas las unidades que se añadan después. El propietario confirmó en la segunda unidad que activar el modo no desbloquea por sí solo: tras abrir con huella permanece desbloqueada. Por ello, encenderlo valida primero el seed propio de la entrada, envía DP33=false, espera un informe Booleano coincidente y después envía una única apertura local DP71, con fecha nueva y respuesta de éxito coincidente. Si falta el seed o pertenece a otra unidad, no conecta ni cambia el modo. Apagarlo también valida primero el seed, envía DP33=true, espera su informe de confirmación y envía una única apertura local DP71 para completar un ciclo con cierre automático habilitado. El propietario indica que cambiar solo DP33 no deja el mecanismo bloqueado. Se reutiliza la orden de apertura verificada; no se ha identificado una orden independiente de cierre. Ambas direcciones requieren el seed de esa unidad antes de modificar DP33.

Si necesita conexión, conecta y espera 1,5 segundos. Después del acuse de transporte y del informe Booleano DP33 esperado, espera otros 1,5 segundos antes de enviar una sola apertura DP71, tanto al activar como al desactivar paso libre. La fecha de apertura se genera después de las esperas. La confirmación DP33 tiene un máximo de 15 segundos; un acuse de transporte no basta para abrir. Toda la secuencia mantiene la exclusión de comandos de esa unidad, sin bloquear otras cerraduras. El historial identifica la espera tras DP33 como `settling_passage_mode`. La apertura independiente y el volumen solo esperan tras conectar si la unidad estaba desconectada.

Si DP33 falla, no envía DP71. Si se confirma el modo pero falta la confirmación de apertura, conserva el estado de paso libre y pide comprobar físicamente antes de repetir: la acción puede haberse realizado. No hay reintento ni reversión automática; no escribe DP70/DP46, no consulta Cloud y no modifica los controles de otras familias. El evento `passage_mode_disabled` (3300) describe el cambio confirmado de modo, no un bloqueo físico confirmado.

**Prueba física confirmada el 29 de noviembre de 2026:** después de instalar la revisión y reiniciar HA, el propietario confirmó que activar y desactivar paso libre funciona correctamente, sin el error anterior de confirmación. Al activar se abre y permanece desbloqueada; al desactivar completa el ciclo y vuelve a bloquear. La revisión añade la pausa de 1,5 segundos entre confirmar DP33 y enviar DP71. Esta validación corresponde a la prueba comunicada, no a todas las condiciones de señal, alimentación o reconexión. Posteriormente, tras fusionar el PR27 y actualizar a **Home Assistant 2026.11.3**, el propietario confirmó también la apertura estando desconectada y la activación y desactivación de paso libre, todas sin errores.

El estado se obtiene de informes reales y recupera el último DP33 guardado al reiniciar. Una consulta de actualización no garantiza que la cerradura informe DP33 de nuevo: cambiar Auto-lock desde Tuya con HA desconectado puede dejar en HA el valor anterior. Sin informe previo, el interruptor muestra estado desconocido, pero permite probar una orden. El propietario ha confirmado que el modo paso libre desde HA funciona y cambia su sensor.

### Estado del motor y entidad lock DLOCK-X1

El esquema declara DP47 como estado del mecanismo, no como contacto de puerta. En una apertura por huella se observó DP47=true y después false. En las aperturas Bluetooth capturadas tanto desde HA como desde Tuya se recibió false después de la apertura, sin el true inicial. Por eso la nueva entidad combina evidencias y no modifica el sensor del motor:

- Un evento de apertura reciente por huella, código, tarjeta u otro método admitido muestra desbloqueada. También lo hace una respuesta DP71 de éxito coincidente con una orden local de esta unidad y sesión.
- Con paso libre activo (DP33=false), una apertura observada mantiene desbloqueada aunque el motor vuelva a false. Activar paso libre por sí solo no inventa una apertura.
- Al desactivar paso libre, conserva el estado y espera nueva evidencia del motor o de apertura. No reutiliza el false anterior ni inicia una espera de cierre solo por cambiar el modo.
- Fuera de paso libre, DP47=true muestra desbloqueada y DP47=false muestra bloqueada.
- Los eventos históricos, duplicados y anteriores a la última evidencia de estado no cambian la entidad. Para considerar un informe en directo se exige una fecha entre el momento de recepción y dos segundos antes, igual al umbral de recuperación de accesos. Un informe sin fecha válida tampoco cambia el estado.
- Tras reiniciar o recargar, si el último DP33 guardado es true (paso libre desactivado), muestra bloqueada como estimación inicial: `state_source: startup_auto_lock` y `state_estimated: true`. Si paso libre estaba activado, falta ese dato o no es Booleano, comienza en desconocido. No restaura el motor antiguo ni reproduce eventos históricos. Una apertura reciente, una respuesta DP71 válida o un informe del motor sustituyen la estimación. Si un DP33 nuevo indica paso libre activado antes de recibir otra evidencia, retira la estimación y vuelve a desconocido. Esta regla se aplica solo al inicio; activar cierre automático durante el funcionamiento no confirma un cierre físico.

Los atributos `state_source` (motor, access_event, dp71, passage_mode, awaiting_motor, startup_auto_lock, auto_lock_timer o unknown), `state_estimated` y `passage_mode` permiten distinguir confirmación y estimación. Con cierre automático conocido puede estimar el cierre según la regla siguiente; no es una garantía de posición física ni de puerta abierta/cerrada. Los eventos sin hora original no permiten demostrar su antigüedad; la clasificación depende de las fechas que proporciona el protocolo.

El propietario observa un bloqueo físico unos 4–5 segundos después de abrir. Solo para DLOCK-X1, tras una apertura reciente, una confirmación DP71 local o un DP47=true, si el último DP33 confirmado indica cierre automático habilitado, se estima el cierre a los **7 segundos desde el último informe de apertura recibido**. Se muestra `state_source: auto_lock_timer` y `state_estimated: true`. Una nueva apertura reinicia la espera; los duplicados y eventos históricos no la reinician. Activar paso libre o retirar la entidad cancela el temporizador. DP47=false confirma el cierre y cancela la espera; un DP47=true nuevo muestra desbloqueada y comienza una nueva espera. No se inicia temporizador con paso libre activo, con ajuste desconocido ni por desactivar paso libre sin una nueva apertura. La estimación no envía comandos, no modifica el sensor del motor, no consulta Cloud y no detecta un fallo físico de cierre. Si llega un informe real DP47 después, sustituye la estimación.

Desbloquear o abrir usa exactamente el botón «Abrir cerradura»: seed en configuración, un DP71 local, misma espera y sin reintento automático. «Bloquear» muestra un aviso de que no hay orden de cierre verificada; no abre, no cambia DP33 ni envía DP46/DP70. Esta entidad y su lógica son exclusivas de DLOCK-X1. El propietario confirmó el arranque con estado bloqueado estimado y el funcionamiento del cierre estimado tras la espera; no constituye una lectura garantizada de la posición del mecanismo.

### Historial de intentos de apertura DLOCK-X1

El diagnóstico `fd50_connection.dp71_attempts` conserva los últimos 20 intentos desde la carga de la entrada, separados por unidad. Incluye hora UTC de inicio/fin, duración, conexión inicial/final, fases con tiempos transcurridos, paquetes escritos, acuse de transporte, respuesta DP71 coincidente y resultado. Distingue espera del bloqueo de comandos, configuración, conexión, escritura, acuse y respuesta de apertura. Si el primer intento falla y el segundo funciona, se conservan ambos.

Solo guarda metadatos: no incluye seed, órdenes, respuestas en bruto ni texto de excepciones. No añade mensajes de log ni reintentos y mantiene los tiempos de espera anteriores. Se borra al reiniciar o recargar la entrada, no al reconectar por Bluetooth.

Para investigar la primera pulsación: instalar, reiniciar, pulsar una vez con la cerradura a la vista y anotar el resultado físico. Si se decide repetir manualmente, comprobar antes que no abrió. Descargar después el diagnóstico de esa entrada, sin reiniciar ni recargar entre ambos intentos y la descarga.

Los datos privados se mantienen fuera de GitHub. Los valores DP70/71 siguen ocultos en diagnósticos e historial y no se registran tramas en bruto de este modelo. Los identificadores, rutas de apertura y políticas de conexión de las demás familias permanecen intactos. La recuperación de eventos pendientes DLOCK-X1 sigue pendiente de validación física.

### Validación y límites conocidos DLOCK-X1

- Se han confirmado conexión, porcentaje de batería, eventos recibidos, volumen, apertura local, conservación del seed tras reiniciar y las dos acciones de paso libre. El historial de intentos permitió identificar los fallos de confirmación.
- Las pruebas automáticas de GitHub usan Home Assistant **2026.12.1** y Python **3.14.10**. El propietario confirmó en HA 2026.11.3 la apertura desde desconexión y las dos acciones de paso libre.
- Sigue pendiente confirmar la recuperación de aperturas y alarmas generadas durante la desconexión. En una prueba tampoco apareció la apertura en el historial de Tuya; no se garantiza que el firmware almacene y entregue todos los eventos.
- El estado `lock` combina informes y estimaciones: DP47 no cambia en todas las aperturas. No hay una orden de cierre independiente verificada; la desactivación de paso libre usa un ciclo de apertura con cierre automático.
- La prueba de paso libre no certifica que nunca falle una primera apertura independiente desde desconexión. Ante un nuevo fallo, comprobar el efecto físico y descargar el diagnóstico antes de reiniciar; no hay reintento automático.

## Actualización inicial sin bloquear el arranque

Al cargar cada entrada, Tuya BLE conserva la consulta inicial de estado por Bluetooth, pero la programa como tarea de fondo vinculada a esa entrada, después de crear las entidades y sus escuchas. Home Assistant no espera a que termine para completar su arranque.

La consulta tiene un límite de **60 segundos**. Si vence, se cancela; una conexión incompleta puede necesitar hasta **5 segundos adicionales de limpieza**. Si falla, se registra un aviso breve con la dirección y el tipo de error, sin contenido de órdenes, claves ni una excepción de tarea sin gestionar. No se añade un reintento de arranque; las políticas normales de conexión y la actualización manual siguen disponibles.

Al descargar la entrada o detener HA se cancela y espera la tarea inicial antes de cerrar el dispositivo. Las rutas antiguas respetan la cancelación, liberan los acuses pendientes y no la convierten en un fallo que programe un reenvío. Una sesión ya autenticada no se desconecta únicamente por cancelar la espera de respuesta de una consulta.

Este cambio no modifica las órdenes ni las secuencias de apertura, los tiempos de paso libre, DP69, los eventos, los identificadores o las políticas periódicas de las cerraduras. No cambia otras integraciones. Queda pendiente comprobar tras instalar que el arranque ya no muestra tareas iniciales `TuyaBLEDevice.update()` retenidas ni excepciones sin gestionar por un fallo de conexión.

## Cerraduras compatibles

| Product ID | Modelo / categoría | Funciones básicas | Eventos Access / Alarm events y recuperación DP69 |
| --- | --- | --- | --- |
| `b3aouluh` | Smart Lock / `jtmspro` | Sí | Sí |
| `okkyfgfs` | P196_V / `ms` | Sí | Aperturas acumuladas recuperadas en las pruebas; alarmas de entrega irregular, también en Tuya; DP69 no confirmado |
| `7a4xvbtt` | JH_V1 / `ms` | Lectura y apertura DP6 probadas; entidad `lock` basada en DP47; interruptor de paso libre validado (DP33 invertido) | DP12 y DP21 recibidos; aperturas pendientes recuperadas; recuperación de alarmas sin confirmar; DP69 no observado |
| `99gv5nmz` | DLOCK-X1 / `jtmspro` | Apertura DP71 local con seed propio, batería DP8, volumen y paso libre probados; `lock` con estado estimado | Access y Alarm events para los informes recibidos; recuperación de pendientes sin confirmar |
| `8gza4o8a` | LA-T01 / `jtmspro` | Batería DP8, alarma DP21, volumen DP31, cierre automático y modo paso libre DP33, motor DP47, entidad `lock` probada; apertura DP71 probada | Access y Alarm events para los DP recibidos; recuperación de pendientes sin probar; DP69 no observado |

La LA-T01 anuncia el servicio BLE `A201`, reconocido por el descubrimiento automático existente. Se usan sus credenciales de la cuenta Tuya configurada en HA. El botón «Actualizar cerradura» establece una conexión y solicita el estado, sin enviar un DP de control. El botón «Preparar y abrir (Tuya Cloud)», exclusivo de este modelo, ha abierto la cerradura en las pruebas físicas, incluso después de usar la app Tuya y de reiniciar HA. Consulta los últimos informes DP19/70/71 de Tuya Cloud, comprueba que la última apertura con el móvil tuvo éxito y construye una orden con fecha nueva. Si falta una sesión de nube o un informe válido, muestra un error y no envía nada. El botón de prueba DP6 se retiró porque no abrió esta unidad. El selector de volumen usa DP31 por BLE con las opciones «mute», «low», «normal» y «high»; conecta antes de enviar si la cerradura está dormida. El volumen usa DP31 local: el propietario verificó que cambiar de «normal» a «low» y después a «high» desde HA cambia el sonido si espera 10 segundos antes de abrir. La acción del selector aguarda esos 10 segundos tras recibir el informe DP31 para dejar tiempo a que se aplique. Al reiniciar HA muestra el último DP31 recibido y guardado localmente; «Actualizar cerradura» solicita el estado por BLE, pero esta unidad no siempre informa DP31, así que el valor restaurado puede estar desactualizado si se cambió desde Tuya mientras HA no lo veía. No consulta Tuya Cloud para leer el volumen. Si nunca se recibió DP31, el selector permanece en `unknown`. El control sigue marcado como experimental hasta comprobar físicamente la espera automática. La entidad `lock` usa DP47 para el estado y la misma apertura local DP71 que el botón para ambas acciones; el propietario confirmó que funciona. El interruptor «Modo paso libre» invierte DP33 (`false` al encender, `true` al apagar) y después envía una sola apertura DP71 local en ambos sentidos. Requiere que DP71 ya esté preparado; no consulta Tuya Cloud. El propietario confirmó que el cambio de modo requiere esta apertura adicional. Los diagnósticos guardan hasta 20 respuestas DP71 recibidas durante la sesión de HA, con el resultado y un indicador de si el número de verificación coincide con el de la respuesta anterior. La primera respuesta no tiene comparación; al reiniciar HA se vacía el historial. El número de verificación nunca se incluye en el diagnóstico.

Las primeras pruebas de volumen abrieron la cerradura inmediatamente después de enviar DP31 y no dieron tiempo a aplicar el cambio; las pruebas con 10 segundos de espera sí cambiaron el sonido. Un informe DP31 con el valor enviado no prueba por sí solo que el ajuste acústico haya cambiado.

«Abrir (Bluetooth local)» es el botón de uso habitual de la LA-T01. Después de abrir una vez con «Preparar y abrir (Tuya Cloud)», reutiliza el identificador y número de verificación validados por esa consulta y envía una orden BLE con fecha nueva, sin consultar Tuya Cloud al pulsarlo. La preparación se guarda por cerradura en el almacenamiento local de HA y se recupera después de reiniciar o recargar la integración. Si aún falta, el botón muestra un error antes de conectar o enviar un DP. Se descarta cuando la cerradura informa de un nuevo DP70 o de un fallo DP71. El diagnóstico solo indica `dp71_local_ready` y `dp71_local_persisted`; no exporta la orden ni el número de verificación. El propietario confirmó que el botón local abre físicamente la cerradura sin salida a Internet, incluso después de reiniciar HA con el proxy Bluetooth disponible por la red local. El botón original continúa disponible para preparar de nuevo si se cambia el emparejamiento.

Una vez configuradas, `b3aouluh`, `okkyfgfs` y `7a4xvbtt` usan las credenciales BLE guardadas en su entrada de HA y sus controles no consultan Tuya Cloud. La LA-T01 necesita una preparación DP71 con Internet **una sola vez después de instalar esta versión**; las aperturas siguientes usan la preparación local persistente, incluso después de reiniciar HA. Si una entrada antigua carece de las credenciales BLE esenciales, la integración intenta recuperarlas y guardarlas; hasta completar esa migración, puede necesitar Internet al arrancar. Las entradas que ya las tienen no inician sesión en Tuya Cloud durante la carga. El alta de una cerradura nueva y la recuperación tras un restablecimiento o un cambio de emparejamiento pueden requerir Tuya Cloud. La preparación DP71 almacenada permite abrir la cerradura; protege las copias de seguridad de HA y sus archivos `.storage` como proteges las demás credenciales de acceso.

El propietario probó esta versión después de reiniciar HA sin salida a Internet: todas sus cerraduras cargaron y respondieron, incluida la apertura DP71 local de la LA-T01.

La instalación de referencia utiliza cuatro `b3aouluh` y una `okkyfgfs`. Se ha probado una `7a4xvbtt` con Home Assistant en modo keep-alive: hubo conexión BLE emparejada, dos reconexiones completadas y recepción de informes en directo. La compatibilidad de otros productos Tuya no está garantizada.

En `7a4xvbtt` se leen batería porcentual (DP8), última alarma (DP21), estado del motor (DP47), accesos (DP12/13/14/15/19/55/62) y alarmas recibidas. También se ofrecen la conexión BLE, RSSI, última conexión, intervalo y el botón de actualización manual. El botón DP6 envía una sola vez `01 01` (abrir, miembro 1), sin pausa ni segundo envío; se ha confirmado que desbloquea físicamente esta unidad. Es el formato descrito por [Tuya para DP6](https://developer.tuya.com/en/docs/iot/ble?id=K9ow3vcpn71ua). La entidad `lock` muestra el último DP47 y usa ese mismo comando de apertura para **Bloquear** y **Desbloquear**, como en las otras cerraduras. La app de Tuya llama a este ajuste «Interruptor de desbloqueo automático»: activado vuelve a bloquear después de abrir y desactivado deja la cerradura abierta. Por ello el interruptor «Modo paso libre» invierte DP33: encenderlo envía `false` (desactivar cierre automático) y apagarlo envía `true`. El propietario ha confirmado que el interruptor funciona físicamente desde HA en esta unidad. La integración mantiene además el sensor «Cierre automático» de solo lectura, que muestra el valor directo de DP33; ambos restauran el último informe recibido. Los DP36 (`auto_lock_time`) y DP46 (`manual_lock`) tampoco se escriben. En la prueba de la `7a4xvbtt`, DP8 informó 100 %, DP47 pasó a `true` durante la apertura y volvió a `false`, DP12 informó valor 100 para una apertura por huella y DP21 informó enum 0 tras una huella incorrecta, coherente con `wrong_finger`. DP33 informó `true` antes de la prueba del interruptor; el funcionamiento del modo paso libre desde HA se confirmó después. Las entidades `event.*` mostraron tanto `fingerprint_unlock` como `wrong_finger` en HA. Se ha comprobado que recupera varias aperturas pendientes. Para generar `wrong_finger` o `wrong_password` esta unidad requiere varios intentos fallidos de huella o código, respectivamente; un solo fallo no genera una alarma. Queda por confirmar si entrega alarmas generadas mientras HA está desconectado y la correspondencia física de los demás valores. No se observó ninguna solicitud DP69.

## Etiquetas de las releases

Las nuevas publicaciones usan la fecha local de España en formato `AAAA.MM.DD`.
Si se publica más de una versión el mismo día, se añaden los sufijos `.01`, `.02`,
etc. La versión de `manifest.json` coincide con la etiqueta. Se conservan las
etiquetas históricas publicadas con el formato anterior.

## Instalación y actualización

**Versión mínima requerida: Home Assistant 2026.11.0.** También se aplica a la instalación manual. HACS/Marketplace lee este requisito desde `hacs.json` para las releases publicadas.

### HACS

1. Añade `https://github.com/carferrer/tuya-ble-cfm` como repositorio personalizado de tipo **Integración**.
2. Instala Tuya BLE CFM.
3. Reinicia Home Assistant.
4. Añade o configura la integración Tuya BLE en **Ajustes → Dispositivos y servicios**.

Un cambio en `main` no implica que se haya publicado una nueva release para HACS. Comprueba qué versión estás instalando.

### Instalación manual de main

1. Descarga [main en ZIP](https://github.com/carferrer/tuya-ble-cfm/archive/refs/heads/main.zip).
2. Copia la carpeta `custom_components/tuya_ble` del ZIP a `/config/custom_components/tuya_ble`.
3. Asegúrate de copiar todos los archivos, incluidos `alarm.py` y `alarm_event.py`.
4. Reinicia Home Assistant y recarga la página del navegador.

Las nuevas entidades se pueden localizar en **Herramientas para desarrolladores → Estados** y en la ficha del dispositivo. Los nombres concretos dependen del nombre asignado a la cerradura y de posibles personalizaciones.

Home Assistant necesita acceso BLE a la cerradura, mediante un adaptador compatible o un proxy Bluetooth ESPHome. La recuperación de registros descrita aquí es local por BLE; no requiere un gateway Tuya Wi-Fi/Bluetooth para descargar esos registros.

## Entidades

| Entidad | DP / función |
| --- | --- |
| Botón `bluetooth_unlock` | DP6 validado en los tres productos; `7a4xvbtt` usa una sola escritura `01 01` |
| Entidad `lock` (`motor_lock`) | Los cuatro productos: estado reportado por DP47; las tres cerraduras anteriores usan DP6 y LA-T01 usa DP71 local para ambas acciones |
| Botón `Actualizar cerradura` | Conexión BLE manual y solicitud de estado actual, los cuatro productos |
| Selector `beep_volume` | DP31, volumen; en LA-T01 aparece como experimental y el cambio desde HA funciona tras 10 segundos de espera |
| Sensor binario `lock_motor_state` | DP47, estado del motor |
| Sensor binario `automatic_lock` | DP33 directo, «Cierre automático» en `7a4xvbtt` y LA-T01; solo lectura |
| Sensor binario `ble_connection` | Sesión Bluetooth emparejada activa con HA, los cuatro productos |
| Sensor `Alarm` | DP21, último valor de alarma recibido |
| Batería | DP8 en `okkyfgfs`, `7a4xvbtt` y LA-T01; DP9 `battery_state` en `b3aouluh` |
| Último anuncio Bluetooth | Fecha y hora del último anuncio recibido, en todos los modos. Se actualiza cada 5 segundos desde la caché de HA, sin conectar, y conserva el último valor tras reiniciar. HA lo muestra en su zona horaria. |
| RSSI | Diagnóstico de señal. En sincronización periódica pasa a desconocido si el último anuncio Bluetooth tiene una antigüedad igual o superior al intervalo configurado; recupera el valor al recibir anuncios recientes. Se comprueba cada 5 segundos sin conectar con la cerradura. Los demás modos conservan su comportamiento. |
| Evento `Access` | Aperturas DP12/13/14/15/19/55/62/63, cuando la cerradura los reporta |
| Sensor `Last access` | Hora de la apertura más reciente, los cuatro productos |
| Evento `Alarm events` | Registros individuales DP21, cuando la cerradura los reporta |
| Interruptor `Modo paso libre` | DP33 directo en `b3aouluh` e invertido en `7a4xvbtt` y LA-T01; esta última pendiente de prueba física; entidad habilitada por defecto |
| Sensor `Last connected` | Última conexión BLE emparejada, los cuatro productos |
| Sensor `Último proxy Bluetooth` | Proxy utilizado en la última conexión BLE emparejada, los cuatro productos |
| Sensor `Update interval` | Intervalo periódico en minutos; 0 en los otros modos, los cuatro productos |

El sensor `Alarm` muestra un estado. `Alarm events` permite reaccionar a cada registro nuevo, incluidos varios fallos consecutivos del mismo tipo con horas distintas. Las alarmas no se convierten en aperturas ni modifican `Last access`.

El sensor `alarm_lock`, en los cuatro productos, guarda por cerradura su último valor DP21 válido y lo recupera tras reiniciar HA. Al actualizar desde una versión anterior, también puede tomar el último registro de alarma que la integración ya había archivado localmente. Una nueva lectura DP21 tiene prioridad sobre el valor guardado. La recuperación no abre una conexión BLE ni vuelve a emitir eventos; hasta recibir una lectura nueva, el estado mostrado es el último conocido. Si una cerradura nunca ha comunicado una alarma y no hay registro previo, el sensor seguirá sin valor hasta el primer DP21.

En `b3aouluh`, una pulsación de `bluetooth_unlock` envía DP6 `true`, espera 500 ms tras completar esa escritura y envía DP6 `false`. Esto reproduce la doble pulsación que funcionó en la instalación, sin necesitar una automatización. En `okkyfgfs`, DP6 es `raw`: envía dos veces `01 01` (orden de apertura e ID de miembro 1 del ejemplo facilitado), con 500 ms entre escrituras. En `7a4xvbtt`, una sola escritura `01 01` se ha validado físicamente. Si la cerradura está desconectada, la integración establece primero una sesión BLE emparejada, espera 500 ms y luego envía DP6 una vez; si ya está conectada, envía DP6 directamente. Esta espera tras la conexión está pendiente de prueba física. No hay reintento automático ni segunda escritura si falla. El botón de apertura y ambas acciones de la entidad `lock` usan esta misma secuencia.

La entidad `lock` de los cuatro productos muestra `locked` cuando el último DP47 Booleano recibido es `false` y `unlocked` cuando es `true`. Sin lectura previa, muestra `unknown`. Las acciones **Bloquear** y **Desbloquear** usan la misma secuencia DP6 de los tres modelos anteriores o la apertura local DP71 de LA-T01, sin cambiar el estado de forma optimista: solo un nuevo DP47 puede actualizarlo. Por tanto, **Bloquear** también envía una orden de apertura y no garantiza el cierre del modo de paso libre. En `b3aouluh`, el paso libre se controla con DP33 directo; en `7a4xvbtt` se usa DP33 invertido, probado en esta unidad; la LA-T01 también usa DP33 invertido de forma experimental, y en `okkyfgfs` no se ha identificado un comando para ese modo. Como la cerradura se desconecta para ahorrar batería, el estado visible es la última lectura conocida y puede quedar desactualizado hasta recibir un nuevo DP47. En las pruebas de `okkyfgfs`, DP47 se recibe al cambiar el motor mientras está conectada, pero no se vuelve a enviar con cada actualización manual.

Al reiniciar HA, `lock`, `lock_motor_state` y `Modo paso libre` recuperan el último DP47 o DP33 Booleano recibido de la cerradura. Una lectura nueva sustituye el valor guardado; los valores provisionales de la caché BLE y las escrituras enviadas desde HA no lo sustituyen. Sin un valor guardado puede verse `unknown` hasta recibir el primer informe correspondiente. El estado del motor y la entidad `lock` están disponibles en los cuatro productos; `Modo paso libre` está disponible en `b3aouluh`, `7a4xvbtt` y LA-T01; la secuencia automática DP33 + DP71 de esta última está pendiente de prueba física.

El interruptor Modo paso libre refleja el DP33 confirmado por la cerradura, invertido en `7a4xvbtt` y LA-T01. En `7a4xvbtt` y LA-T01, si la cerradura está desconectada, establece una sesión BLE emparejada, espera 500 ms y después escribe DP33; si ya está conectado, escribe sin esa espera. El nuevo intervalo tras la conexión está pendiente de prueba física. En LA-T01, la orden comprueba antes que la apertura DP71 local esté preparada, escribe DP33, espera 500 ms y envía una sola apertura DP71 local; solo después espera la confirmación DP33. Si falta la preparación, no escribe DP33. Habilitar la entidad no activa físicamente el modo. Las entidades deshabilitadas por defecto en la versión experimental se habilitan al cargar la integración; una deshabilitación manual del usuario se respeta. Se conserva el mismo `unique_id` y `entity_id`. En `b3aouluh`, `7a4xvbtt`, LA-T01 (`8gza4o8a`) y DLOCK-X1 (`99gv5nmz`), el evento `Access` emite `passage_mode_enabled` (`event_type_id: 33`) al observar la transición confirmada de paso libre desactivado a activado y `passage_mode_disabled` (`event_type_id: 3300`) al observar la transición inversa. Ambos conservan `dp_id: 33` y `method: passage_mode`. Se respeta la polaridad: DP33=true activa paso libre en `b3aouluh`; DP33=false lo activa en las otras tres familias. No se emiten eventos con informes repetidos, al restaurar el estado durante el arranque de HA ni por enviar una orden sin recibir confirmación. Los cambios confirmados recibidos mientras se carga el almacenamiento se publican en orden, sin duplicar informes idénticos. Un primer estado sin valor previo solo establece la referencia. Son avisos del cambio de modo, no confirmaciones de apertura o bloqueo físico, y no se publican como alarma. Desactivar paso libre no implica que el mecanismo ya esté cerrado. `okkyfgfs` queda excluida porque no tiene un control de paso libre implementado. La hora del evento es la de recepción en HA; no es un registro histórico de apertura.

`Last connected` conserva durante la desconexión la hora de la última conexión BLE emparejada vista por este proceso de HA. Tras un reinicio empieza sin valor hasta la siguiente conexión. `Update interval` muestra los minutos configurados en modo periódico; muestra 0 en los modos bajo demanda, detección de actividad y keep-alive. Ninguno de estos sensores abre conexiones BLE adicionales. El botón `Actualizar cerradura` fuerza una conexión y una lectura de estado únicamente cuando se pulsa; la conexión vuelve a seguir el modo de ahorro configurado.

`Último proxy Bluetooth` muestra el `friendly_name` de ESPHome y la dirección del proxy que estableció la última conexión BLE emparejada con la cerradura. Si no está disponible el `friendly_name`, usa su nombre técnico. Conserva ese dato al desconectarse y al reiniciar HA. Usa el origen del cliente conectado, que puede ser distinto del proxy que recibió el último anuncio. Si el cliente Bluetooth no informa del proxy utilizado o aún no hubo una conexión válida, aparece `unknown`. Es un sensor de diagnóstico; no fija la cerradura a un proxy ni inicia conexiones adicionales.

`ble_connection` es un sensor de diagnóstico que muestra `on` solo mientras HA tiene una sesión BLE emparejada con la cerradura. Muestra `off` al desconectarse por ahorro de batería o por pérdida del enlace. No mide si la cerradura sigue cerca o anuncia por Bluetooth, y no inicia conexiones adicionales.

## Conexión y ahorro de batería

La política se configura por cerradura en las opciones de la integración.

| Modo | Funcionamiento |
| --- | --- |
| Solo bajo demanda (`on_demand`) | Sin sincronización periódica ni reconexión por anuncios de actividad; conecta cuando una operación lo requiere. |
| Detectar actividad (`power_save`) | Utiliza el detector de actividad de anuncios BLE para intentar conectar. Es el modo predeterminado; no garantiza detectar cada acción física. |
| Sincronización periódica (`periodic_sync`) | Conecta cada intervalo configurado para actualizar y recuperar registros. La detección por anuncios queda desactivada. |
| Siempre conectada (`keep_alive`) | Desactiva la desconexión por inactividad y utiliza un supervisor de reconexión cada 30 segundos. |

Intervalos disponibles: **1, 2, 5, 10, 15, 30 y 60 minutos; 5, 12 y 24 horas**. El valor predeterminado del intervalo es 5 minutos y se utiliza en modo periódico.

En `7a4xvbtt` aún no se ha caracterizado el patrón de anuncios BLE. Aunque se elija «Detectar actividad», la integración no inicia conexiones a partir de sus anuncios: para probar la recuperación de eventos usa **Sincronización periódica** o el botón **Actualizar cerradura**. Así se evita aplicar a este modelo los umbrales medidos para otras cerraduras.

El ahorro utiliza desconexión por inactividad, con un plazo base de 30 segundos y ajustes según la operación y el modo. Las entidades de eventos aprovechan las conexiones existentes; no añaden sondeos propios.

Las conexiones de cerraduras distintas se inician de forma independiente. Cada una conserva su bloqueo de conexión para evitar intentos duplicados sobre la misma cerradura, mientras Home Assistant gestiona las conexiones disponibles de los proxies Bluetooth. Si una cerradura o su proxy tarda en conectar, las demás ya no esperan a que terminen sus reintentos.

En modo periódico, los avisos se reciben al sincronizar, no necesariamente en el momento del suceso. Un intervalo mayor reduce la frecuencia de conexiones y aumenta la espera de los avisos. No se ha medido todavía la autonomía final de las baterías.

En el diagnóstico, `periodic_sync_success_count` cuenta los ciclos cuyas **dos solicitudes de estado reciben confirmación del transporte**. Un timeout, una solicitud omitida durante la desconexión o una excepción no suman un éxito; `periodic_sync_last_error` registra el fallo y se limpia al iniciar el siguiente ciclo. Una confirmación no garantiza datos de batería o eventos nuevos: para comprobarlos hay que consultar los DP recibidos y sus fechas. El contador no añade consultas ni reintentos y conserva el intervalo y la ventana de desconexión existentes.

## Recuperación de registros locales

En `b3aouluh`, DP69 participa en la recuperación de registros pendientes. La integración responde a la solicitud de la cerradura y confirma los registros con fecha mediante un acuse de recibo de un byte de éxito (`0x00`).

La corrección del acuse de recibo permitió comprobar que se reciben varios registros en una misma conexión, tanto aperturas como alarmas. No se asume una capacidad concreta de almacenamiento de la cerradura ni una conservación ilimitada.

Los registros pueden llegar del más reciente al más antiguo. Por eso:

- `event_time` conserva la hora original del suceso.
- `received_at` indica cuándo lo recibió la integración.
- `Last access` conserva la mayor fecha de apertura, aunque llegue después un registro más antiguo.
- El estado de una entidad `event.*` es la hora de emisión en Home Assistant; para archivar el suceso se debe usar `event_time`.

### Limitación conocida: alarmas de `okkyfgfs`

En la cerradura `okkyfgfs` de esta instalación se ha observado una entrega irregular de alarmas DP21, también al utilizar la app oficial de Tuya. Por tanto, **no se garantiza recibir ni recuperar todas las alarmas**. Esto apunta a una limitación de la cerradura o de su firmware, aunque no se ha determinado la causa exacta.

En la prueba con conexión continua llegaron las tres alarmas provocadas (huella incorrecta, código incorrecto y huella incorrecta). En otra prueba, con HA desconectado, se provocaron cinco fallos y una apertura válida: al reconectar solo se recibió la primera alarma y la apertura. Las aperturas acumuladas se han recuperado correctamente en las pruebas realizadas.

La integración procesa los registros que recibe y aplica su protección contra duplicados. Las alarmas de este modelo deben tratarse como avisos complementarios, no como un historial completo de todos los intentos fallidos. La recepción de eventos antiguos en conexiones posteriores, incluso tras reiniciar HA, debe interpretarse mediante `event_time` (hora del suceso) y `received_at` (hora de recepción).

Esta investigación queda cerrada por ahora como una limitación conocida. Esta observación corresponde a la unidad `okkyfgfs` probada; la recuperación de aperturas y alarmas mediante DP69 sigue validada para las `b3aouluh`.

### Protección contra duplicados

Access y Alarm events guardan por separado hasta **200 claves por cerradura**, persistidas en el almacenamiento de Home Assistant.

- Un registro ya conocido dentro de esa ventana no vuelve a emitir un evento.
- En la primera inicialización, el historial que ya esté en memoria establece una base silenciosa.
- Los registros nuevos que lleguen después sí pueden emitir avisos, incluso si son antiguos y se acaban de recuperar de la cerradura.
- En posteriores cargas, se procesan los registros del historial que aún no se hayan visto.
- Un registro expulsado de la ventana de 200 claves podría volver a emitirse si se recibe de nuevo.
- Dos registros con el mismo DP, hora y valor no se pueden distinguir.

Añadir un atributo nuevo, como `event_type_id`, no fuerza a reproducir eventos antiguos: aparecerá con el siguiente registro nuevo.

## Catálogo de aperturas

| DP | event_type_id | event_type | method |
| --- | --- | --- | --- |
| 12 | 12 | `fingerprint_unlock` | `fingerprint` |
| 13 | 13 | `password_unlock` | `password` |
| 14 | 14 | `dynamic_password_unlock` | `dynamic_password` |
| 15 | 15 | `card_unlock` | `card` |
| 19 | 19 | `ble_unlock` | `ble` |
| 55 | 55 | `temporary_password_unlock` | `temporary_password` |
| 62 | 62 | `phone_remote_unlock` | `phone_remote` |
| 63 | 63 | `voice_remote_unlock` | `voice_remote` |

Se aceptan los DP de apertura declarados como `DT_VALUE`. La integración emite únicamente los registros que recibe; no deduce una apertura a partir del estado del motor o de haber pulsado el botón de desbloqueo.

## Eventos de modo paso libre

Se publican en `Access`, solo para las familias con paso libre implementado: `b3aouluh`, `7a4xvbtt`, LA-T01 (`8gza4o8a`) y DLOCK-X1 (`99gv5nmz`). No envían órdenes a la cerradura ni modifican los controles, alarmas o registros de apertura.

| DP | event_type_id | event_type | method |
| --- | --- | --- | --- |
| 33 | 33 | `passage_mode_enabled` | `passage_mode` |
| 33 | 3300 | `passage_mode_disabled` | `passage_mode` |

El ID 33 existente se mantiene. El ID 3300 identifica la desactivación, aunque el DP de origen continúa siendo 33. La hora es la de recepción en HA y `recovered` es false. No se añaden `member_id` ni `access_value`, porque no es una apertura identificada. El evento de desactivación no confirma un bloqueo físico.

Si se usa el catálogo MSSQL `eventos_cerraduras_tuya`, añadir este tipo antes de registrar los nuevos eventos:

```sql
IF NOT EXISTS (
    SELECT 1 FROM dbo.eventos_cerraduras_tuya WHERE id_evento = 3300
)
BEGIN
    INSERT INTO dbo.eventos_cerraduras_tuya (id_evento, nombre_evento)
    VALUES (3300, N'passage_mode_disabled');
END;
```

No se cambia la estructura de la tabla histórica. Una automatización que ya escucha la entidad `event.…_access` e inserta el atributo `event_type_id` no necesita cambios, salvo que filtre explícitamente los tipos permitidos. Este SQL no se ejecuta desde la integración.

## Catálogo de alarmas

Todas utilizan **DP21**, de tipo `DT_ENUM`.

| alarm_value | event_type_id | event_type |
| --- | --- | --- |
| 0 | 2100 | `wrong_finger` |
| 1 | 2101 | `wrong_password` |
| 2 | 2102 | `wrong_card` |
| 3 | 2103 | `wrong_face` |
| 4 | 2104 | `tongue_bad` |
| 5 | 2105 | `too_hot` |
| 6 | 2106 | `unclosed_time` |
| 7 | 2107 | `tongue_not_out` |
| 8 | 2108 | `pry` |
| 9 | 2109 | `key_in` |
| 10 | 2110 | `low_battery` |
| 11 | 2111 | `power_off` |
| 12 | 2112 | `shock` |

Los valores de alarma desconocidos o los registros con fechas inválidas se ignoran en la entidad de eventos.

## Atributos de los eventos

| Atributo | Contenido |
| --- | --- |
| `event_type` | Nombre del tipo, según los catálogos |
| `event_type_id` | Entero estable: DP de apertura, 33/3300 para paso libre o 2100 + enum de alarma |
| `dp_id` | DP de origen |
| `event_time` | Fecha original, ISO 8601 en UTC |
| `received_at` | Fecha de recepción, ISO 8601 en UTC |
| `delay_seconds` | Diferencia entre recepción y suceso, limitada a un mínimo de cero |
| `recovered` | Verdadero cuando la diferencia supera 2 segundos; es una clasificación por retraso |
| `method` | Método de apertura, solo Access |
| `access_value` | Entero original del registro de apertura |
| `member_id` | Alias de `access_value` por compatibilidad |
| `alarm_value` | Enum original de alarma, solo Alarm events |

`access_value` no se interpreta como una identidad de usuario confirmada: su significado depende del método y del dispositivo. `event_type_id` es una convención de esta integración, no un identificador de registro proporcionado por Tuya.

## Ejemplo: aperturas y alarmas por Pushover

Sustituye las entidades y la acción `notify.pushover` por las de tu instalación. El ejemplo utiliza la cerradura del salón.

La automatización escucha cambios de las entidades de evento. Utiliza `trigger.to_state.attributes` para conservar los datos de cada aviso cuando se recibe un lote. El modo en cola admite hasta 100 ejecuciones pendientes/activas.

```yaml
alias: "Accesos y alarmas salón → Pushover"
triggers:
  - trigger: state
    entity_id:
      - event.cerradura_puerta_salon_access
      - event.cerradura_puerta_salon_alarm_events
    not_to:
      - "unavailable"
      - "unknown"

conditions:
  - condition: template
    value_template: >-
      {{ trigger.to_state is not none
         and trigger.to_state.attributes.get('event_time') is not none
         and trigger.to_state.attributes.get('received_at') is not none }}

actions:
  - action: notify.pushover
    data:
      title: >-
        {% if trigger.to_state.attributes.get('dp_id') == 21 %}
          Alarma puerta salón
        {% else %}
          Apertura puerta salón
        {% endif %}
      message: |-
        {% set a = trigger.to_state.attributes %}
        Tipo: {{ a.get('event_type', 'desconocido') }}
        ID de tipo: {{ a.get('event_type_id', 'sin ID') }}
        {% if a.get('dp_id') != 21 %}
        Método: {{ a.get('method', 'desconocido') }}
        {% endif %}
        Hora suceso: {{ as_local(as_datetime(a['event_time'])).strftime('%d/%m/%Y %H:%M:%S') }}
        Hora recepción: {{ as_local(as_datetime(a['received_at'])).strftime('%d/%m/%Y %H:%M:%S') }}
        DP: {{ a.get('dp_id') }}
        Valor Tuya: {{ a.get('alarm_value', a.get('access_value')) }}
        Recuperado: {{ 'Sí' if a.get('recovered') else 'No' }}
        Retraso: {{ a.get('delay_seconds') }} segundos

mode: queued
max: 100
```

Para probarla, genera un nuevo acceso o alarma y espera la sincronización. Ejecutar manualmente las acciones no proporciona el contexto `trigger` que utiliza la plantilla. Los registros históricos nuevos para la integración también pueden generar notificaciones.

Referencias: [entidades de evento](https://www.home-assistant.io/integrations/event/), [Pushover](https://www.home-assistant.io/integrations/pushover/).

## Archivo externo en MSSQL

La integración proporciona los datos; **no escribe directamente en MSSQL**. La automatización o servicio que los archive debe guardar cada evento recibido.

Modelo de campos propuesto:

| Campo | Uso |
| --- | --- |
| `Id` | `BIGINT IDENTITY`, clave de cada fila |
| `DeviceId` | Identificador estable de la cerradura, asignado o resuelto por el archivador |
| `EventTypeId` | `event_type_id`, referencia al catálogo de tipos |
| `EventTimeUtc` | Hora original normalizada a UTC |
| `ReceivedAtUtc` | Hora de recepción normalizada a UTC |
| `RawValue` | `access_value` o `alarm_value` |

El tipo de evento y la fila del histórico tienen identificadores distintos. Para evitar reinserciones puede usarse una clave única sobre `DeviceId + EventTypeId + EventTimeUtc + RawValue`, conservando la precisión de la fecha original. Dos sucesos idénticos con el mismo timestamp de la cerradura no se podrán distinguir. `DeviceId` no es un atributo añadido a estos eventos: debe aportarlo el archivador a partir de la entidad de origen.

## Compatibilidad y robustez BLE

Los constructores sugieren IDs en su dominio correcto (`button`, `binary_sensor`, `select` o `sensor`). Los `unique_id` existentes se conservan; no se renombran ni eliminan entidades registradas para aplicar esta corrección.

El parser valida longitudes, estructura, cifrado y CRC. Los frames válidos fragmentados se recomponen; los inválidos o incompletos se descartan y el receptor puede recuperarse con el siguiente inicio de frame. Los errores de longitud de datos se contienen en el procesamiento de notificaciones.

Los problemas recuperables de orden de paquetes se registran en debug y los frames inválidos en warning. Estas mejoras no cambian el protocolo DP69 ni convierten una conexión fallida en una conexión válida.

El volcado temporal de respuestas DP31 usado para investigar el volumen se retiró. En LA-T01, incluso con el registro de depuración activado, no se vuelcan los fragmentos BLE en bruto ni los valores DP70/DP71. Los demás modelos mantienen sus niveles de log anteriores.

Se conserva el transporte BLE de este fork. La migración al transporte upstream 0.12.x no se incorporó porque las pruebas físicas mostraron regresiones.

## Diagnóstico y trabajo pendiente

El diagnóstico de la integración incluye DP recibidos con sus horas, actividad BLE, contadores de recuperación DP69 y estado de la política de conexión.

Se han observado fallos `starting notifications failed`, `GATT Error 133`, desconexiones inesperadas y algún timeout. Una señal débil puede influir, pero el mensaje por sí solo no identifica la causa. La mejora de limpieza de conexiones fallidas, reintentos y nivel de log está **pendiente**; no forma parte de los cambios de eventos ya validados.

También quedan pendientes:

- Validar la nueva entidad `lock` de `okkyfgfs`. El botón DP6 `raw` y la recuperación de aperturas acumuladas ya se han probado. La entrega irregular de alarmas se documenta arriba como limitación conocida; no se asume que use DP69.
- Verificar la correspondencia numérica de `low_battery` en DP21 de `okkyfgfs`: el modelo declara tres opciones, pero su descripción utiliza la enumeración general de alarmas.
- Identificar, si existe, un comando de paso libre para `okkyfgfs`. Su modelo declara DP47 como solo lectura y no incluye un control específico de paso libre.
- Probar físicamente los métodos de apertura y alarmas aún no ensayados.
- Medir la autonomía real con los distintos intervalos de conexión.
- Implementar, si se necesita, el envío externo a MSSQL.

## Prueba del modo paso libre

Los diagnósticos de una cerradura `b3aouluh` mostraron DP33 (`DT_BOOL`) y DP47 en `false` en estado normal, `true` con el botón interior en modo abierto y de nuevo `false` tras desactivarlo. La prueba física posterior confirmó que encender y apagar DP33 desde HA cambia el modo de paso libre en esa cerradura. Las otras cerraduras `b3aouluh` aún requieren validación física.

El interruptor **Modo paso libre** está habilitado por defecto como entidad en `b3aouluh`, `7a4xvbtt` y LA-T01. No cambia DP6, DP47, DP69 ni la política de conexiones. En `7a4xvbtt`, el interruptor de la app desactivado deja la cerradura abierta, por lo que la integración invierte el valor DP33. El propietario ha confirmado que el interruptor funciona desde HA en su unidad. En LA-T01, el propietario comprobó que tras cambiar DP33 hay que enviar una apertura DP71 local para aplicar el modo, tanto al activarlo como al desactivarlo. Para repetir la prueba en otra unidad:

1. Instala la rama experimental y reinicia Home Assistant.
2. En **Ajustes → Dispositivos y servicios → Entidades**, busca «Modo paso libre» y «Cierre automático». En `7a4xvbtt` y LA-T01, el interruptor debe mostrar el estado opuesto al sensor cuando DP33 esté informado. En LA-T01 ambos pueden estar desconocidos hasta la primera lectura BLE de DP33. Una entidad deshabilitada manualmente por el usuario seguirá deshabilitada hasta volver a habilitarla.
3. Con la cerradura a la vista, enciende «Modo paso libre» en HA. En `7a4xvbtt` y LA-T01 se envía DP33 `false`; en LA-T01 se envía además una apertura DP71 local. Comprueba si se apaga «Cierre automático» y permanece abierta después. En `b3aouluh` se envía DP33 `true`.
4. Apágalo desde HA. En `7a4xvbtt` y LA-T01 se envía DP33 `true`; en LA-T01 se envía además una apertura DP71 local. Comprueba si vuelve a bloquear después. En `b3aouluh` se envía DP33 `false`. Si no hay confirmación en 15 segundos, la acción mostrará un error; el efecto físico puede haber ocurrido igualmente, así que inspecciona la cerradura antes de repetirla.
5. Guarda diagnósticos y los mensajes del registro para comparar DP33 y DP47.

En `b3aouluh` y `7a4xvbtt`, el interruptor solo acepta un DP33 Booleano previamente reportado. En LA-T01 puede enviar el primer DP33 Booleano aunque no haya un informe BLE anterior, porque su esquema de producto declara ese DP; el estado permanece desconocido hasta recibirlo. La escritura espera una notificación posterior de la cerradura con el valor solicitado. El transporte modifica su caché local al enviar un DP, por lo que ese valor local **no** se considera confirmación. La entidad muestra la última lectura recibida y puede estar desactualizada mientras la cerradura esté desconectada. No se programa ningún cambio automático ni se fuerza una reversión al agotar el tiempo de espera.

## Validación

La suite cubre el parser BLE, el alcance de los productos, las políticas de conexión, los IDs de entidades, las acciones y estados de `lock` en los cuatro productos, la restauración de alarmas por cerradura y el comportamiento de los eventos: tipos, fechas, duplicados, carga inicial y recargas. También se comprueba con Ruff, Hassfest y HACS.

Las pruebas de entidades utilizan dobles ligeros de los límites de Home Assistant. Se complementan con las pruebas físicas descritas arriba; no equivalen a haber probado todos los tipos de evento en todas las cerraduras.

## Créditos y licencia

Derivado del proyecto `ha-tuya-ble/ha_tuya_ble` y de sus colaboradores.

Licencia MIT. Consulta los archivos de licencia incluidos en el repositorio.
