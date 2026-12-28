FROM node:22-alpine AS build

WORKDIR /app
COPY packages/frontend-sdk /packages/frontend-sdk
COPY applications/hidata_manage_frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY applications/hidata_manage_frontend ./
RUN npm run build

FROM nginx:1.27-alpine
COPY applications/hidata_manage_frontend/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
