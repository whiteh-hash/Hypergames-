shader_type canvas_item;

// Shader verificado HiperGames (capacidad shaders_2d, plataformas): aura
// pulsante sobre el jugador.

uniform vec4 tint_color : source_color = vec4(0.85, 0.6, 1.0, 1.0);
uniform float pulse_strength : hint_range(0.0, 1.0) = 0.5;

void fragment() {
	vec4 tex = texture(TEXTURE, UV);
	float pulse = 0.5 + 0.5 * sin(TIME * 3.0);
	vec3 rgb = mix(tex.rgb, tint_color.rgb, 0.25 * pulse * pulse_strength + 0.1 * pulse_strength);
	COLOR = vec4(rgb, tex.a);
}
