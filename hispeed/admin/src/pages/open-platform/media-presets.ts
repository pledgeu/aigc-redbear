export type MediaProtocol = "wavespeed_v3" | "token6688_v1";

export function connectionPreset(protocol: MediaProtocol, taskType: string) {
  if (protocol === "token6688_v1")
    return {
      prompt_field: "prompt",
      parameter_map: {
        music_mode: "mode",
        music_style: "style",
        music_title: "title",
        duration: "duration",
      },
    };
  return {
    prompt_field: taskType === "text_to_audio" ? "text" : "prompt",
    parameter_map:
      taskType === "text_to_audio"
        ? { speaker: "voice_id" }
        : { duration: "duration" },
  };
}

type Connection = {
  protocol?: MediaProtocol;
  task_type: string;
  parameter_map?: Record<string, string>;
};

export function publicationPreset(connection?: Connection) {
  if (connection?.protocol === "token6688_v1")
    return {
      parameters: {
        music_mode: { type: "string", enum: ["instrumental", "song"] },
        duration: { type: "integer", enum: [10] },
      },
      defaults: { music_mode: "instrumental", duration: 10 },
    };
  const hasDuration = !!connection?.parameter_map?.duration;
  return {
    parameters:
      connection?.task_type === "text_to_audio" &&
      connection.parameter_map?.speaker
        ? { speaker: { type: "string" } }
        : hasDuration
          ? { duration: { type: "integer", enum: [5] } }
          : {},
    defaults: hasDuration ? { duration: 5 } : {},
  };
}
