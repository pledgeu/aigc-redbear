if ($host != $server_name) { return 421; }
root __ROOT__/web;
server_tokens off;
client_max_body_size 205m;
access_log /var/log/nginx/hispeed-access.log hs_independent;
error_log /var/log/nginx/hispeed-error.log crit;
add_header X-Content-Type-Options nosniff always;
add_header X-Frame-Options DENY always;
add_header Referrer-Policy no-referrer always;
add_header Content-Security-Policy "base-uri 'self'; object-src 'none'; frame-ancestors 'none'; script-src 'self'" always;
add_header Cache-Control $hs_static_cache always;
gzip_types text/css application/javascript image/svg+xml;
proxy_http_version 1.1;
proxy_set_header Connection "";
proxy_set_header Host $host;
proxy_set_header X-Real-IP $remote_addr;
proxy_set_header X-Forwarded-For $remote_addr;
proxy_set_header X-Forwarded-Proto https;
proxy_set_header X-Forwarded-Host $host;
proxy_set_header Forwarded "";
proxy_set_header Cookie $hs_session;
proxy_cache off;
proxy_buffering off;
proxy_request_buffering off;
proxy_next_upstream off;
proxy_connect_timeout 5s;
proxy_send_timeout 310s;
proxy_read_timeout 310s;
limit_req_status 429;

location ~ ^/api/auth/(?:login|register|phone/login|email/code|sms/(?:challenge|code))$ {
    limit_req zone=hs_login burst=15 nodelay;
    client_max_body_size 32k;
    proxy_pass http://127.0.0.1:18541;
}
location ~ ^/api/orders/payments/notify/(alipay|wechat_pay)$ {
    limit_except POST { deny all; }
    client_max_body_size 1m;
    proxy_pass http://127.0.0.1:18541;
}
location ~ ^/api/orders/payments/.+/(?:mock|sandbox)/ { return 404; }
location ^~ /api/admin/ { proxy_pass http://127.0.0.1:18542; }
location /api/ { proxy_pass http://127.0.0.1:18541; }
location = /admin { return 308 /admin/; }
location ^~ /admin/assets/ { try_files $uri =404; }
location /admin/ { try_files $uri /admin/index.html; }
location ^~ /assets/ { try_files $uri =404; }
location ^~ /legal/ { try_files $uri =404; }
location = / { try_files /index.html =404; }
location ~ ^/(?:home|login|register|unavailable|payment(?:/result)?|settings/sessions|(?:hispeed|developers)(?:/.*)?)/?$ {
    try_files /index.html =404;
}
location / { return 404; }
