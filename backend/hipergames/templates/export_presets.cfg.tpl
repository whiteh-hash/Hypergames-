[preset.0]

name="Web"
platform="Web"
runnable=true
dedicated_server=false
custom_features=""
export_filter="all_resources"
include_filter=""
exclude_filter=""
export_path="export/web/index.html"

[preset.0.options]

custom_template/debug=""
custom_template/release=""
variant/extensions_support=false
vram_texture_compression/for_desktop=true
vram_texture_compression/for_mobile=false
html/export_icon=true
html/custom_html_shell=""
html/head_include=""
html/canvas_resize_policy=2
html/focus_canvas_on_start=true
html/experimental_virtual_keyboard=false
progressive_web_app/enabled=false

[preset.1]

name="Android"
platform="Android"
runnable=true
dedicated_server=false
custom_features=""
export_filter="all_resources"
include_filter=""
exclude_filter=""
export_path="export/android/prototipo.apk"

[preset.1.options]

gradle_build/use_gradle_build=false
gradle_build/export_format=0
arch/armeabi-v7a=true
arch/arm64-v8a=true
arch/x86=false
arch/x86_64=false
version/code=1
version/name=""
package/unique_name="com.hipergames.prototype"
package/name="Prototipo HiperGames"
package/signed=true
package/app_category=2
screen/immersive_mode=true
xr_features/xr_mode=0
