FROM node:20-alpine AS base
WORKDIR /app

COPY package.json package-lock.json* ./
RUN npm ci --silent --no-audit --progress=false || npm install

COPY . .

# The base path is baked in at build time (Next.js inlines NEXT_PUBLIC_*).
# It makes the app work behind the Q-PRIME gateway at /assistant/.
ARG NEXT_PUBLIC_BASE_PATH=/assistant
ENV NEXT_PUBLIC_BASE_PATH=$NEXT_PUBLIC_BASE_PATH

RUN npm run build

EXPOSE 3000

ENV NODE_ENV=production
ENV PORT=3000

CMD ["npm", "start"]
