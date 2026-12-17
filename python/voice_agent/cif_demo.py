
def cif_demo(alphas, threshold=1.0):
    '''
    简化版 CIF 积分触发表示
    alphas: 每个时间帧的权重
    threshold: 触发阈值

    这里只演示累积和触发，
    暂不实现真实 CIF 的跨阈值权重分配
    '''
    accumulated = 0.0
    token_count = 0

    for i, alpha in enumerate(alphas):
        accumulated += alpha
        print(
            f'Frame {i + 1}: '
            f'alpha={alpha:.2f}'
            f'accumulated={accumulated:.2f}'
        )

        if accumulated >= threshold:
            token_count += 1
            accumulated -= threshold

            print(
                '  >>> Fire! '
                f'Token count = {token_count}'
            )
    print('\n预测 Token 数量: ', token_count)

if '__main__' == __name__:
    alphas = [
        0.2, 0.4, 0.6, 0.8,
        0.3, 0.7, 0.5, 0.5,
    ]

    cif_demo(alphas)
    
