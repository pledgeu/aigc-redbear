import { retainedShowcaseKey } from "@/features/showcase/model/operation-key";
import { workspaceUrl } from "@/shared/lib/workspace-navigation";
import { onBeforeUnmount, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { showcaseApi } from "@/shared/api/showcase";
import { mockEnabled } from "@/shared/config/runtime";
import { resolveRemixTarget } from "@/features/showcase/model/remix-target";
export function useShowcaseRemix(publicId: () => string, title: () => string) {
  const router = useRouter(),
    remixing = ref(false);
  let active = true,
    version = 0;
  watch(publicId, () => {
    version++;
    remixing.value = false;
  });
  onBeforeUnmount(() => {
    active = false;
    version++;
  });
  async function remix() {
    if (remixing.value) return;
    const current = ++version;
    remixing.value = true;
    try {
      const result = await showcaseApi.remix(
        publicId(),
        `${title()} - 同款`,
        retainedShowcaseKey(`remix:${publicId()}`, {
          publicId: publicId(),
          title: `${title()} - 同款`,
        }),
      );
      if (!active || current !== version) return;
      if (result.status === "failed")
        throw new Error("作品复制失败，请稍后重试");
      if (!result.target_path) {
        ElMessage.info("作品正在复制，请稍后重试");
        return;
      }
      const target = resolveRemixTarget(result.target_path);
      if (!target) throw new Error("复制结果的跳转地址无效，请到项目列表查看");
      ElMessage.success(
        mockEnabled ? "已复制到本地演示项目" : "已复制到你的项目",
      );
      if (/^\/canvas(?:[/?#]|$)/.test(target))
        window.location.assign(workspaceUrl(target));
      else await router.push(target);
    } catch (error) {
      if (active && current === version)
        ElMessage.error(error instanceof Error ? error.message : "做同款失败");
    } finally {
      if (active && current === version) remixing.value = false;
    }
  }
  return { remixing, remix };
}
