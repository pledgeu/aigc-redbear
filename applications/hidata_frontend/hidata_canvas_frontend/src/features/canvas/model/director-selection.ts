import { cloneDirector, type DirectorScene } from "./director-studio.ts";
export function directorSelection(
  scene: DirectorScene,
  current: string[],
  id: string,
  additive = false,
  isolate = false,
): string[] {
  const object = scene.objects.find((item) => item.id === id);
  if (!object) return additive ? current : [];
  const ids =
    !isolate && object.groupId
      ? scene.objects
          .filter((item) => item.groupId === object.groupId)
          .map((item) => item.id)
      : [id];
  if (!additive) return ids;
  return ids.every((item) => current.includes(item))
    ? current.filter((item) => !ids.includes(item))
    : [...new Set([...current, ...ids])];
}
export function groupDirectorObjects(scene: DirectorScene, ids: string[]) {
  const members = scene.objects.filter((item) => ids.includes(item.id));
  if (members.length < 2 || members.some((item) => item.locked))
    throw new Error("请选择至少两个未锁定对象");
  const group = {
    id: crypto.randomUUID(),
    name: `组合 ${scene.groups.length + 1}`,
  };
  scene.groups.push(group);
  members.forEach((item) => (item.groupId = group.id));
  return group.id;
}
export function duplicateDirectorObjects(scene: DirectorScene, ids: string[]) {
  const members = scene.objects.filter((item) => ids.includes(item.id));
  if (members.length + scene.objects.length > 80)
    throw new Error("片场最多放置 80 个对象");
  const groupMap = new Map<string, string>();
  for (const group of scene.groups) {
    const count = members.filter((item) => item.groupId === group.id).length;
    if (count >= 2) groupMap.set(group.id, crypto.randomUUID());
  }
  const copies = members.map((item) => ({
    ...cloneDirector(item),
    id: crypto.randomUUID(),
    name: `${item.name} 副本`,
    locked: false,
    position: [item.position[0] + 1, item.position[1], item.position[2]] as [
      number,
      number,
      number,
    ],
    groupId: groupMap.get(item.groupId) || "",
  }));
  for (const [old, id] of groupMap)
    scene.groups.push({
      id,
      name: `${scene.groups.find((item) => item.id === old)?.name || "组合"} 副本`,
    });
  scene.objects.push(...copies);
  return copies.map((item) => item.id);
}
