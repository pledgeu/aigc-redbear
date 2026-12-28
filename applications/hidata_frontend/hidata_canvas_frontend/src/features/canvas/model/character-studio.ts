/** Character direction is kept with the Canvas document, including generated versions. */
export type CharacterCategory =
  "face" | "features" | "body" | "styling" | "voice";
export type CharacterControl = {
  id: string;
  label: string;
  group: string;
  min: number;
  preview?: boolean;
  negative?: string;
  positive?: string;
};
const control = (
  id: string,
  label: string,
  group: string,
  min = 0,
  preview = false,
  negative = "",
  positive = "",
): CharacterControl => ({ id, label, group, min, preview, negative, positive });
export const characterCategories: {
  id: CharacterCategory;
  label: string;
  icon: string;
}[] = [
  { id: "face", label: "脸部精修", icon: "◎" },
  { id: "features", label: "脸部与身体特征", icon: "◇" },
  { id: "body", label: "身材塑形", icon: "↕" },
  { id: "styling", label: "服装造型", icon: "♧" },
  { id: "voice", label: "音色音调", icon: "♫" },
];
export const faceGroups = ["皮肤", "眉眼", "鼻子", "嘴唇", "脸部", "妆造"];
export const characterControls: CharacterControl[] = [
  control("smooth", "质感磨皮", "皮肤", 0, true),
  control(
    "freckles",
    "雀斑保留与强化",
    "皮肤",
    0,
    true,
    "",
    "保留并强化脸颊与鼻梁原有雀斑，原图没有时添加自然浅棕色细小雀斑",
  ),
  control("beauty", "AI 美颜", "皮肤"),
  control("texture", "皮肤纹理", "皮肤", 0, true),
  control("brightness", "皮肤透亮", "皮肤", 0, true),
  control("rosy", "皮肤红润", "皮肤", 0, true),
  control("whiten", "皮肤美白", "皮肤", 0, true),
  control(
    "eyeLeft",
    "眼睛大小（左）",
    "眉眼",
    -100,
    true,
    "缩小左眼",
    "放大左眼",
  ),
  control(
    "eyeRight",
    "眼睛大小（右）",
    "眉眼",
    -100,
    true,
    "缩小右眼",
    "放大右眼",
  ),
  control(
    "eyeWidth",
    "眼睛宽度",
    "眉眼",
    -100,
    true,
    "缩短眼睛宽度",
    "增加眼睛宽度",
  ),
  control(
    "eyeHeight",
    "眼睛高度",
    "眉眼",
    -100,
    true,
    "减小眼睛高度",
    "增加眼睛高度",
  ),
  control("eyeDistance", "眼距", "眉眼", -100, true, "缩小眼距", "增大眼距"),
  control("browHeight", "眉毛上下", "眉眼", -100, true, "降低眉毛", "抬高眉毛"),
  control(
    "eyeVertical",
    "眼睛上下",
    "眉眼",
    -100,
    true,
    "降低眼睛位置",
    "抬高眼睛位置",
  ),
  control(
    "browThickness",
    "眉毛粗细",
    "眉眼",
    -100,
    true,
    "收细眉毛",
    "加粗眉毛",
  ),
  control(
    "browDistance",
    "眉间距离",
    "眉眼",
    -100,
    true,
    "缩小眉间距",
    "增大眉间距",
  ),
  control("darkCircles", "祛黑眼圈", "眉眼"),
  control("noseWidth", "鼻翼宽度", "鼻子", -100, true, "收窄鼻翼", "加宽鼻翼"),
  control("noseHeight", "鼻子长度", "鼻子", -100, true, "缩短鼻子", "拉长鼻子"),
  control("noseBridge", "鼻梁立体度", "鼻子"),
  control("mouthWidth", "嘴唇宽度", "嘴唇", -100, true, "收窄嘴唇", "加宽嘴唇"),
  control(
    "lipFullness",
    "嘴唇饱满度",
    "嘴唇",
    -100,
    true,
    "减薄嘴唇",
    "丰润嘴唇",
  ),
  control("smile", "微笑", "嘴唇"),
  control("faceWidth", "脸部宽度", "脸部", -100, true, "收窄脸型", "加宽脸型"),
  control("chin", "下巴长度", "脸部", -100, true, "缩短下巴", "拉长下巴"),
  control("jaw", "下颌宽度", "脸部", -100, true, "收窄下颌", "加宽下颌"),
  control("makeupStrength", "妆容浓度", "妆造"),
  control(
    "height",
    "身高比例",
    "身材",
    -100,
    false,
    "降低身高比例",
    "增加身高比例",
  ),
  control(
    "legs",
    "腿部长度",
    "身材",
    -100,
    false,
    "缩短腿部比例",
    "增加腿部比例",
  ),
  control("shoulders", "肩膀宽度", "身材", -100, true, "收窄肩膀", "加宽肩膀"),
  control(
    "bodyWidth",
    "身体宽度",
    "身材",
    -100,
    true,
    "收窄身体轮廓",
    "增加身体宽度",
  ),
  control("waist", "腰部宽度", "身材", -100, true, "收窄腰部", "增加腰部宽度"),
  control("arms", "手臂粗细", "身材", -100, true, "收细手臂", "增加手臂围度"),
  control(
    "legWidth",
    "腿部粗细",
    "身材",
    -100,
    true,
    "收细腿部",
    "增加腿部围度",
  ),
  control("posture", "挺拔姿态", "身材"),
  control("neck", "颈部长度", "身材", -100, false, "缩短颈部", "延长颈部"),
];
export const featureOptions = [
  "保持原样",
  "脸颊雀斑",
  "全脸雀斑",
  "泪痣",
  "浅疤痕",
  "自定义",
];
export const hairOptions = [
  "保持原样",
  "长直发",
  "大波浪",
  "波波头",
  "齐肩短发",
  "高马尾",
  "低马尾",
  "丸子头",
  "编发",
  "利落短发",
  "古风盘发",
];
export const makeupOptions = [
  "保持原样",
  "素颜",
  "日常淡妆",
  "清透裸妆",
  "桃花妆",
  "冷艳妆",
  "复古妆",
  "舞台妆",
];
export const outfitOptions: Record<string, string[]> = {
  现代: [
    "休闲衬衫与长裤",
    "职业西装",
    "针织衫",
    "简约连衣裙",
    "运动套装",
    "街头穿搭",
  ],
  古风: ["唐制汉服", "宋制汉服", "明制汉服", "侠客劲装"],
  仙侠: ["飘逸仙侠长袍", "轻甲剑客", "素色道袍"],
  民国: ["素雅旗袍", "长衫", "民国西装"],
  科幻: ["未来机能服", "星际制服", "赛博朋克外套"],
  礼服: ["黑色晚礼服", "白色礼服", "正式燕尾服"],
};
const templateRoot = `${import.meta.env?.BASE_URL || "/"}images/character-templates`;
export const characterRegions = [
  "东亚",
  "南亚",
  "欧洲",
  "非洲",
  "美洲",
  "其他",
];
export const characterPresets = [
  {
    name: "清新女主",
    region: "东亚",
    gender: "女性",
    age: "青年",
    description:
      "一位二十五岁的东亚女性，清澈自然的眼神，黑色长发，淡蓝色针织衫与白色长裤，真实自然的皮肤细节，轻松亲切。",
    image: `${templateRoot}/qingxin.jpg`,
    thumbnail: `${templateRoot}/qingxin-thumb.jpg`,
  },
  {
    name: "都市男主",
    region: "东亚",
    gender: "男性",
    age: "青年",
    description:
      "一位二十八岁的东亚男性，利落黑色短发，立体自然的五官，白色衬衫与深灰色长裤，沉稳自信，现代都市气质。",
    image: `${templateRoot}/urban.jpg`,
    thumbnail: `${templateRoot}/urban-thumb.jpg`,
  },
  {
    name: "古风侠客",
    region: "东亚",
    gender: "男性",
    age: "青年",
    description:
      "一位三十岁的古风侠客，束发，深色层叠劲装与布靴，坚毅温和的神情，真实影视定妆照质感。",
    image: `${templateRoot}/wuxia.jpg`,
    thumbnail: `${templateRoot}/wuxia-thumb.jpg`,
  },
  {
    name: "优雅长者",
    region: "东亚",
    gender: "女性",
    age: "老年",
    description:
      "一位六十五岁的东亚女性，自然银白短发，温和坚定的眼神，面部保留真实年龄纹理，优雅米色套装。",
    image: `${templateRoot}/elder.jpg`,
    thumbnail: `${templateRoot}/elder-thumb.jpg`,
  },
];
export type CharacterPreset = (typeof characterPresets)[number];
export type CharacterDraft = {
  id: string;
  name: string;
  gender: string;
  age: string;
  description: string;
  sourceUrl: string;
  sourceNodeId: string;
  originalSourceUrl?: string;
  region?: string;
  frame: "half" | "full";
  model: string;
  imageResolution?: string;
  values: Record<string, number>;
  selections: Record<string, string>;
  detail: string;
  referenceUrl: string;
  /** Uploaded local preview guides the final render without replacing the identity source. */
  adjustmentPreviewUrl?: string;
  voice: {
    model: string;
    speaker: string;
    selectionMode?: "auto" | "manual";
    text: string;
    speed: number;
    pitch: number;
    volume: number;
    previewUrl?: string;
  };
};
export type CharacterVersion = {
  nodeId: string;
  url: string;
  draft: CharacterDraft;
  saved?: boolean;
};
export type CharacterRecord = {
  version: 1;
  draft: CharacterDraft;
  saved: boolean;
  updatedAt: string;
};
export function newCharacterDraft(): CharacterDraft {
  return {
    id: crypto.randomUUID(),
    name: "未命名角色",
    gender: "不指定",
    age: "不指定",
    description: "",
    sourceUrl: "",
    sourceNodeId: "",
    frame: "half",
    model: "",
    values: {},
    selections: {},
    detail: "",
    referenceUrl: "",
    voice: {
      model: "",
      speaker: "zh_female_vv_uranus_bigtts",
      selectionMode: "auto",
      text: "你好，很高兴认识你。让我们一起开始新的故事。",
      speed: 1,
      pitch: 0,
      volume: 1,
    },
  };
}
export const cloneCharacter = (draft: CharacterDraft): CharacterDraft =>
  JSON.parse(JSON.stringify(draft));
export function characterPrompt(draft: CharacterDraft): string {
  const references = characterReferences(draft);
  const referenceNumber = (url: string) => references.indexOf(url) + 1;
  const adjustments = characterControls.flatMap((item) => {
    const value = Math.max(
      item.min,
      Math.min(100, Number(draft.values[item.id]) || 0),
    );
    if (!value) return [];
    const strength =
      Math.abs(value) <= 30 ? "轻微" : Math.abs(value) <= 65 ? "适度" : "明显";
    return [
      `${strength}${value < 0 ? item.negative || `减少${item.label}` : item.positive || `增加${item.label}`}（强度 ${Math.abs(value)}/100）`,
    ];
  });
  const labels: Record<string, string> = {
    feature: "面部与身体特征",
    featureDetail: "特征位置与细节",
    hair: "发型",
    hairColor: "发色",
    makeup: "妆容",
    lipstick: "唇色",
    outfit: "服装",
    blemish: "皮肤处理",
  };
  for (const [key, value] of Object.entries(draft.selections)) {
    if (value && value !== "保持原样" && labels[key])
      adjustments.push(
        `${labels[key]}：${key === "outfit" ? characterOutfitInstruction(value) : key === "blemish" && (draft.values.freckles || draft.selections.feature?.includes("雀斑")) ? "去除痘痘与非雀斑色斑，保留明确指定的雀斑" : value}`,
      );
  }
  return [
    draft.sourceUrl
      ? "编辑参考图1中的同一角色。严格保持人物身份及未要求修改的五官、年龄、肤色。优先执行目标构图与明确调整；未要求改变的姿势和背景才保持原样，原图服装与取景不能覆盖换装或构图要求。"
      : "生成一张单人影视角色定妆照，人物自然，五官清晰，柔和摄影棚光线，干净中性背景。",
    `角色：${draft.name}。${[draft.gender, draft.age].filter((value) => value !== "不指定").join("，")}。${draft.description.trim()}${draft.sourceUrl ? "。以上为角色背景信息；没有指定换装或发型时沿用现状，明确的新造型优先，不恢复旧服装或旧发型。" : ""}`,
    draft.frame === "full"
      ? "目标构图【全身】：拉远镜头，从头顶到鞋底完整入镜，头顶和鞋底各留约5%边距，双脚鞋子必须可见。原图若为半身，向下补全身体、裤装及鞋履，不能直接返回半身裁切。四肢自然，比例协调。"
      : "目标构图【半身】：拉近镜头，仅呈现头顶至腰部，脸部和上半身占据画面主体，画面下沿裁在腰线附近，膝盖、小腿与双脚必须在画面之外；原图若为全身，必须重新取景，不能保留全身缩略图或用空白填充。",
    adjustments.length
      ? `只执行以下明确调整：\n${adjustments.join("；")}。`
      : "",
    draft.adjustmentPreviewUrl
      ? `参考图${referenceNumber(draft.adjustmentPreviewUrl)}是参考图1的局部调整目标预览。以其五官比例和肤质效果为目标，保留参考图1的人物身份。已呈现在预览中的调整不要再次叠加；修复局部变形边缘，保持自然解剖结构和真实细节。其他未预览的要求按明确调整列表执行。`
      : "",
    draft.referenceUrl
      ? `参考图${referenceNumber(draft.referenceUrl)}仅用于发型、妆容和服装造型，不借用其中人物的脸部身份。`
      : "",
    draft.values.freckles || draft.selections.feature?.includes("雀斑")
      ? "雀斑是必须可辨认的角色特征。磨皮、美颜、透亮和美白不能抹除雀斑；保留其自然不规则分布与皮肤纹理，不做成痘痘或规则圆点。"
      : "精修皮肤时保留原有雀斑、痣和真实纹理，除非用户明确要求祛斑。",
    draft.selections.outfit && draft.selections.outfit !== "保持原样"
      ? "换装必须明显替换可见上装、下装及相应鞋履的款式、廓形和材质。不能只添加背包、饰品或调色，不能继续沿用原图整套穿搭。参考图的人脸身份与服装分离，仅锁定同一张脸。"
      : "",
    draft.detail.trim() ? `补充要求：${draft.detail.trim()}` : "",
    "保持真实皮肤纹理，避免塑料感、过度磨皮、肢体畸变。半身模式只展示腰部以上服装，不能为了展示裤装或鞋履扩展为全身。只输出一张符合目标半身或全身构图的人物照片，不要文字、水印、多格或前后对比拼图。",
  ]
    .filter(Boolean)
    .join("\n");
}
export function characterReferences(draft: CharacterDraft) {
  return [
    ...new Set(
      [
        draft.sourceUrl,
        draft.adjustmentPreviewUrl || "",
        draft.referenceUrl,
      ].filter(Boolean),
    ),
  ];
}

const portraitFamilies = [
  { label: "Nano Banana 2", prefixes: ["nano-banana-2"] },
  { label: "Image2", prefixes: ["gpt-image-2", "azure-gpt-image-2"] },
  { label: "Nano Banana", prefixes: ["nano-banana"] },
  { label: "Nano Banana Pro", prefixes: ["nano-banana-pro"] },
  { label: "Nano Banana 2.1", prefixes: ["nano-banana-2-1"] },
];

type PortraitModel = {
  code: string;
  capabilities?: { qualities?: string[] | null; resolutions?: string[] | null };
};

function portraitFamily(code: string) {
  const prefix = code.replace(/-(?:image-edit|text-to-image)$/, "");
  return portraitFamilies.find((family) => family.prefixes.includes(prefix));
}

export function characterModelOptions<T extends PortraitModel>(
  models: T[],
  edit: boolean,
  previous = "",
) {
  const suffix = edit ? "image-edit" : "text-to-image";
  return portraitFamilies.flatMap((family) => {
    const choices = models.filter(
      (model) =>
        family.prefixes.some(
          (prefix) => model.code === `${prefix}-${suffix}`,
        ) &&
        (family.label !== "Image2" ||
          ((!model.capabilities?.qualities ||
            model.capabilities.qualities.includes("low")) &&
            (!model.capabilities?.resolutions ||
              model.capabilities.resolutions.includes("2k")))),
    );
    const preferred = previous.replace(
      /-(?:image-edit|text-to-image)$/,
      `-${suffix}`,
    );
    const model =
      choices.find((candidate) => candidate.code === preferred) || choices[0];
    return model ? [{ label: family.label, model }] : [];
  });
}

// The 80-point sheet has its own server-validated Image2 recipe.
export function characterSheetModel<T extends PortraitModel>(
  models: T[],
  edit: boolean,
) {
  return characterModelOptions(models, edit).find(
    (option) => option.label === "Image2",
  )?.model;
}

export function characterPortraitSelection<T extends PortraitModel>(
  options: { label: string; model: T }[],
  previous: string,
) {
  const family = portraitFamily(previous)?.label;
  return (
    options.find((option) => option.model.code === previous) ||
    options.find(
      (option) => family && portraitFamily(option.model.code)?.label === family,
    ) || options[0]
  );
}

export function characterImageConfig(draft: CharacterDraft) {
  const edit = characterReferences(draft).length > 0;
  const family = portraitFamily(draft.model);
  if (!family || !draft.model.endsWith(edit ? "-image-edit" : "-text-to-image"))
    throw new Error(
      `当前没有可用的${edit ? "图像编辑" : "图片生成"}模型，请重新选择`,
    );
  const image2 = family.label === "Image2";
  return {
    model: draft.model,
    ratio: "3:4",
    // An empty resolution survives canvas rehydration for the original Banana, which has no size option.
    resolution: image2
      ? "2k"
      : family.label === "Nano Banana"
        ? ""
        : draft.imageResolution || "2k",
    ...(image2 ? { quality: "low" } : {}),
    imageEditMode: edit ? "edit" : "generate",
  };
}

export function characterOutfitInstruction(value: string) {
  return value === "街头穿搭"
    ? "街头穿搭：宽松廓形印花T恤或连帽卫衣、叠穿机能夹克、宽腿工装长裤、厚底运动鞋；以黑灰搭配明显撞色细节，整体街头潮流风，替换原有服装组合"
    : `${value}；完整更换为这一风格的服装组合，廓形与单品清晰可辨`;
}
export function characterVoiceGender(
  draft: CharacterDraft,
): "male" | "female" | "" {
  if (draft.gender === "男性") return "male";
  if (draft.gender === "女性") return "female";
  const text = draft.description;
  const male = /男性|男生|男子|男孩|男人|男主|\bmale\b|\bman\b/i.test(text);
  const female = /女性|女生|女子|女孩|女人|女主|\bfemale\b|\bwoman\b/i.test(
    text,
  );
  return male === female ? "" : male ? "male" : "female";
}
export function characterVoiceOptions(model?: {
  code: string;
  default_params: Record<string, unknown>;
  capabilities?: { speaker_type?: string };
}) {
  if (!model || model.capabilities?.speaker_type === "cloned") return [];
  const builtin =
    model.code === "doubao-seed-tts-2-0"
      ? [
          {
            id: "zh_male_m191_uranus_bigtts",
            label: "中文男声 · 云舟 2.0",
            gender: "male",
          },
          {
            id: "zh_female_vv_uranus_bigtts",
            label: "中文女声 · Vivi",
            gender: "female",
          },
        ]
      : [];
  const configured = String(model.default_params.speaker || "");
  const id =
    model.code === "doubao-seed-tts-2-0" &&
    configured === "zh_male_M392_conversation_wvae_bigtts"
      ? "zh_male_m191_uranus_bigtts"
      : configured;
  if (id && !builtin.some((v) => v.id === id))
    builtin.push({
      id,
      label: String(model.default_params.speaker_name || "模型默认音色"),
      gender: /zh_male/.test(id)
        ? "male"
        : /zh_female/.test(id)
          ? "female"
          : "",
    });
  return builtin;
}
export function matchCharacterVoice(
  draft: CharacterDraft,
  options: ReturnType<typeof characterVoiceOptions>,
) {
  // Migrate the incompatible built-in voice without changing other manual choices.
  if (
    draft.voice.speaker === "zh_male_M392_conversation_wvae_bigtts" &&
    options.some((v) => v.id === "zh_male_m191_uranus_bigtts")
  ) {
    draft.voice.speaker = "zh_male_m191_uranus_bigtts";
  }
  if (draft.voice.selectionMode === "manual") return;
  const gender = characterVoiceGender(draft);
  const match = gender
    ? options.find((v) => v.gender === gender)
    : options.find((v) => v.id === draft.voice.speaker) || options[0];
  draft.voice.speaker = match?.id || "";
  draft.voice.selectionMode = "auto";
}
