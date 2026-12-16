-- Average share of daily trending views captured by each category, per region
SELECT region, category_name,
       ROUND(AVG(view_share_pct), 2) AS avg_view_share_pct,
       SUM(video_count)              AS trending_videos
FROM category_analytics
GROUP BY region, category_name
ORDER BY region, avg_view_share_pct DESC;
