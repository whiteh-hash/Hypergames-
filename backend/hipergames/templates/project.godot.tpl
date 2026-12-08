; Engine configuration file.
; HiperGames -> proyecto Godot 4 generado automaticamente.

config_version=5

[application]

config/name="{{ title }}"
run/main_scene="res://scenes/main.tscn"
config/features=PackedStringArray("4.2")
config/icon="res://icon.png"
; El juego del usuario arranca DIRECTAMENTE en su escena: sin imagen de boot
; splash (y por tanto sin el logo de Godot) en pantalla. El color de arranque
; es el fondo de la paleta del diseño, para que el primer frame ya sea del
; juego y no una pantalla de la herramienta con la que se fabricó.
boot_splash/show_image=false
boot_splash/use_filter=false
boot_splash/fullsize=false
boot_splash/bg_color={{ splash_bg }}

[display]

window/size/viewport_width={{ view_w }}
window/size/viewport_height={{ view_h }}
window/stretch/mode="canvas_items"
window/stretch/aspect="keep"

[rendering]

renderer/rendering_method="gl_compatibility"
renderer/rendering_method.mobile="gl_compatibility"
; Android exige ETC2/ASTC para poder exportar (Godot 4.7: sin esta clave el
; export aborta con "ETC2/ASTC texture compression is required")
textures/vram_compression/import_etc2_astc=true
