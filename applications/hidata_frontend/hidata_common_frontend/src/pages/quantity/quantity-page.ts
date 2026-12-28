import { computed, defineComponent, onMounted, ref, watch } from "vue";
import { ElIcon, ElMessage } from "element-plus";
import { useRouter } from "vue-router";
import { paymentsEnabled } from "@hidata/frontend-sdk/environment";
import { authFetch, hasAuthSession } from "@/shared/api/auth";
import {
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  Coin,
  Headset,
  Picture,
  VideoCamera,
} from "@element-plus/icons-vue";

type UsageKind = "all" | "image" | "video" | "music" | "text";
type UsageStatus =
  | "pending"
  | "running"
  | "succeeded"
  | "success"
  | "completed"
  | "failed"
  | string;

type UsageRecord = {
  id: number;
  kind: Exclude<UsageKind, "all">;
  title: string;
  prompt_type: string;
  model: string;
  model_desc: string;
  created_at: string;
  cost_point: number;
  status: UsageStatus;
  status_label: string;
  output_url?: string | null;
  canvas_id?: string | null;
};

type UsageListResponse = {
  records: UsageRecord[];
  total: number;
  page: number;
  page_size: number;
  current_point: number;
  available_models: string[];
};

type ApiResponse<T> = {
  code: number;
  message: string;
  success: boolean;
  data?: T;
};

const typeOptions: Array<{ label: string; value: UsageKind }> = [
  { label: "全部类型", value: "all" },
  { label: "图片生成", value: "image" },
  { label: "视频生成", value: "video" },
  { label: "音乐生成", value: "music" },
  { label: "文本生成", value: "text" },
];

const dayOptions = [
  { label: "最近7天", value: 7 },
  { label: "最近30天", value: 30 },
  { label: "最近90天", value: 90 },
  { label: "全部时间", value: 0 },
];

const pageSizeOptions = [10, 20, 50];

export default defineComponent({
  name: "Quantity",
  components: {
    ArrowDown,
    ArrowLeft,
    ArrowRight,
    Coin,
    ElIcon,
    Headset,
    Picture,
    VideoCamera,
  },
  setup() {
    const router = useRouter();
    const loading = ref(false);
    const records = ref<UsageRecord[]>([]);
    const availableModels = ref<string[]>([]);
    const total = ref(0);
    const currentPoint = ref(0);
    const selectedKind = ref<UsageKind>("all");
    const selectedModel = ref("all");
    const selectedDays = ref(7);
    const page = ref(1);
    const pageSize = ref(10);

    const balanceCreditText = computed(() =>
      currentPoint.value.toLocaleString("en-US"),
    );
    const totalPages = computed(() =>
      Math.max(1, Math.ceil(total.value / pageSize.value)),
    );
    const modelOptions = computed(() => {
      return [
        { label: "全部模型", value: "all" },
        ...availableModels.value.map((model) => ({
          label: model,
          value: model,
        })),
      ];
    });
    const visiblePages = computed(() =>
      buildVisiblePages(page.value, totalPages.value),
    );

    const loadUsage = async () => {
      const token = hasAuthSession();
      if (!token) {
        records.value = [];
        total.value = 0;
        currentPoint.value = 0;
        return;
      }

      loading.value = true;
      try {
        const params = new URLSearchParams({
          kind: selectedKind.value,
          model: selectedModel.value,
          days: String(selectedDays.value),
          page: String(page.value),
          page_size: String(pageSize.value),
        });
        const response = await authFetch(
          `/api/generation/usage?${params.toString()}`,
        );
        const result =
          (await response.json()) as ApiResponse<UsageListResponse>;
        if (!response.ok || result.code !== 200 || !result.data) {
          throw new Error(result.message || "用量统计加载失败");
        }
        records.value = Array.isArray(result.data.records)
          ? result.data.records
          : [];
        availableModels.value = Array.isArray(result.data.available_models)
          ? result.data.available_models
          : [];
        total.value = Number(result.data.total || 0);
        currentPoint.value = Number(result.data.current_point || 0);
      } catch (error: any) {
        records.value = [];
        availableModels.value = [];
        total.value = 0;
        ElMessage.error(error.message || "用量统计加载失败");
      } finally {
        loading.value = false;
      }
    };

    const resetAndLoad = () => {
      page.value = 1;
      void loadUsage();
    };

    const goPage = (nextPage: number) => {
      const normalized = Math.min(totalPages.value, Math.max(1, nextPage));
      if (normalized === page.value) return;
      page.value = normalized;
      void loadUsage();
    };

    const changePageSize = () => {
      page.value = 1;
      void loadUsage();
    };

    const viewWork = (record: UsageRecord) => {
      if (record.output_url) {
        window.open(record.output_url, "_blank", "noopener,noreferrer");
        return;
      }
      ElMessage.info("该任务暂时没有可查看的作品地址");
    };

    const goPayment = () => {
      void router.push("/payment");
    };

    watch([selectedKind, selectedModel, selectedDays], resetAndLoad);

    onMounted(() => {
      void loadUsage();
    });

    return {
      balanceCreditText,
      changePageSize,
      dayOptions,
      goPage,
      goPayment,
      paymentsEnabled,
      loading,
      modelOptions,
      page,
      pageSize,
      pageSizeOptions,
      records,
      selectedDays,
      selectedKind,
      selectedModel,
      total,
      totalPages,
      typeOptions,
      visiblePages,
      viewWork,
    };
  },
});

function buildVisiblePages(
  current: number,
  total: number,
): Array<number | "ellipsis"> {
  if (total <= 5) {
    return Array.from({ length: total }, (_, index) => index + 1);
  }
  if (current <= 3) return [1, 2, 3, "ellipsis", total];
  if (current >= total - 2) return [1, "ellipsis", total - 2, total - 1, total];
  return [1, "ellipsis", current, "ellipsis", total];
}
