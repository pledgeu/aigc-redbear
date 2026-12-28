<template>
  <section class="quantity-view">
    <section class="quantity-view__hero">
      <h1>用量统计</h1>
      <p>查看每条生成任务的模型调用与积分消耗</p>
      <article class="quantity-view__balance">
        <span class="quantity-view__balanceIcon"
          ><el-icon><Coin /></el-icon
        ></span>
        <div>
          <span>当前积分</span>
          <strong>{{ balanceCreditText }}</strong>
        </div>
        <em>credits</em>
      </article>
      <button v-if="paymentsEnabled" type="button" class="quantity-view__buy" @click="goPayment">
        购买套餐
      </button>
    </section>

    <section class="quantity-view__panel">
      <div class="quantity-view__filters">
        <label>
          <select v-model="selectedKind">
            <option
              v-for="option in typeOptions"
              :key="option.value"
              :value="option.value"
            >
              {{ option.label }}
            </option>
          </select>
          <el-icon><ArrowDown /></el-icon>
        </label>
        <label>
          <select v-model="selectedModel">
            <option
              v-for="option in modelOptions"
              :key="option.value"
              :value="option.value"
            >
              {{ option.label }}
            </option>
          </select>
          <el-icon><ArrowDown /></el-icon>
        </label>
        <label>
          <select v-model.number="selectedDays">
            <option
              v-for="option in dayOptions"
              :key="option.value"
              :value="option.value"
            >
              {{ option.label }}
            </option>
          </select>
          <el-icon><ArrowDown /></el-icon>
        </label>
      </div>

      <div v-if="loading" class="quantity-view__state">正在加载用量统计...</div>
      <div v-else-if="!records.length" class="quantity-view__state">
        暂无用量记录
      </div>
      <div
        v-else
        class="quantity-view__table"
        role="table"
        aria-label="用量统计列表"
      >
        <article
          v-for="record in records"
          :key="record.id"
          class="quantity-view__row"
          role="row"
        >
          <div class="quantity-view__task">
            <span class="quantity-view__taskIcon" :class="`is-${record.kind}`">
              <el-icon>
                <VideoCamera v-if="record.kind === 'video'" />
                <Picture v-else-if="record.kind === 'image'" />
                <Headset v-else />
              </el-icon>
            </span>
            <div>
              <strong>{{ record.title }}</strong>
              <small>{{ record.prompt_type }}</small>
            </div>
          </div>
          <div class="quantity-view__model">
            <strong>{{ record.model }}</strong>
            <small>{{ record.model_desc }}</small>
          </div>
          <time>{{
            new Date(record.created_at).toLocaleString("zh-CN", {
              hour12: false,
            })
          }}</time>
          <strong class="quantity-view__cost"
            >-{{ record.cost_point }} credits</strong
          >
          <div class="quantity-view__status">
            <span
              :class="`is-${record.status === 'failed' ? 'failed' : record.status === 'pending' || record.status === 'running' ? 'processing' : 'done'}`"
            ></span>
            <em>{{ record.status_label }}</em>
          </div>
          <button
            class="quantity-view__workLink"
            type="button"
            :disabled="!record.output_url"
            @click="viewWork(record)"
          >
            <span>{{ record.output_url ? "查看作品" : "-" }}</span>
            <el-icon v-if="record.output_url"><ArrowRight /></el-icon>
          </button>
        </article>
      </div>

      <footer class="quantity-view__pagination">
        <div class="quantity-view__pages">
          <button
            type="button"
            aria-label="上一页"
            :disabled="page <= 1"
            @click="goPage(page - 1)"
          >
            <el-icon><ArrowLeft /></el-icon>
          </button>
          <template
            v-for="(item, index) in visiblePages"
            :key="`${item}-${index}`"
          >
            <span v-if="item === 'ellipsis'">...</span>
            <button
              v-else
              :class="{ 'is-active': item === page }"
              type="button"
              @click="goPage(item)"
            >
              {{ item }}
            </button>
          </template>
          <button
            type="button"
            aria-label="下一页"
            :disabled="page >= totalPages"
            @click="goPage(page + 1)"
          >
            <el-icon><ArrowRight /></el-icon>
          </button>
        </div>
        <label class="quantity-view__pageSize">
          <select v-model.number="pageSize" @change="changePageSize">
            <option v-for="size in pageSizeOptions" :key="size" :value="size">
              {{ size }} 条/页
            </option>
          </select>
          <el-icon><ArrowDown /></el-icon>
        </label>
      </footer>
    </section>
  </section>
</template>

<script lang="ts" src="./quantity-page.ts"></script>
<style src="./quantity-page.css"></style>
