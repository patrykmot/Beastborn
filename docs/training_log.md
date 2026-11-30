# Results of last training(2026.10.29)
![img.png](../docs/pic/img.png)

# Results of training (2026.10.29 20:10)
![img_1.png](../docs/pic/img_1.png)

# Results of training (2026.10.30 23:10)
![img_2.png](../docs/pic/img_2.png)

# Results of training (2026.10.31 22:10)
![img.png](pic/img3.png)
Does not look good at all. Added additional layers for Conv2D.

# Results of training (2026.10.31 23:10)
![img.png](pic/img_4.png)

Looks kind of better. The idea to improve is to AI_STEP_COST should be scaled with leaving units!.

# Results of training (2026.11.3)
Looks much better with Cosine Annealing with Warm Restarts implemented!

![img.png](pic/img_5.png)


# Results of training (2026.11.3 22:12)
Looks much better with Cosine Annealing with Warm Restarts implemented!
![img.png](pic/img4.png)

# Results of training (2026.11.4 22:12)
Looks even better! :)
![img_1.png](pic/img_6.png)


# Results of training (2026.11.8 )
Does not looks much better.
![img_1.png](pic/img_7.png)

# Results of training (2026.11.9 )
Does not looks good. 
![img_1.png](pic/img_9.png)

# Results of training (2026.11.12 )
This is kind of rolled back version to  2026.4.11. Not sure if its better, and its not full rollback. But it looks a bit better than from previous (11.8).
![img_1.png](pic/img_10.png)

# Results of training (2026.11.14 )
Looks there is an improvement - 50% was reached of evaluation vs good1 bot.
![img.png](pic/img_11.png)

# Results of training (2026.11.14 22:56)
Looks there is a huge improvement because I was setting opponent to play best moves allways!
Looks superb good, get 77% of wind against good1! It happened on epoch 200 training. Next idea? Less cycles, and longer one like 3 X 50 epoches! 

![img.png](pic/img_12.png)

# Results of training (2026.11.15 14:43)
Maximum wins vs good1 was 78% in epoch 208. This learning was ONE long cycle only with 300 epoches. After epoch 240 Average did not raised.
Idea now is to use this or 2026.11.14 as second opponent. 
![img.png](img.png)

# Results of training (2026.11.18)
Looks super good. Benchmark won 64% vs ai_bot.safetensors.good4.20261115
![img_1.png](pic/img_13.png)

# Results of training (2026.11.21)
Looks super good. Benchmark  won 66% vs ai_bot.safetensors.good4.20261115

![img_1.png](pic/img_14.png)

# Results of trainingADVENTURE (2026.11.26)
Looks not so good, most of the games are ending as stopped - add killing of boss at the end?
![img_1.png](pic/img_15.png)


# Results of training (2026.11.29) normal network (not adventure)
Looks very good! New network with turns as input and max moves.
![img_1.png](pic/img_16.png)


# Results of training (2026.11.30) Adventure
I think looks good. I lost it 2/2 haha
![img_1.png](pic/img_17.png)
